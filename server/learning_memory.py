"""H105. Replay one chat memory in a fresh, in-memory App archive."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import re
import sqlite3

import advisory_routing
import feng_shui
import impression_insight
import impression_questions
import impressions
import memory_events as events
import storage
import turn_router  # Initialize the chat_images / lab_store import cycle as in the App.


BASELINE = ('复用人理聊天的 memory_events.Recall 与 storage.memory。前一天的一段对话只放一条旧事，'
            '当前对话放历史。按旧事进入回答上下文计取回，主动关心用固定的提及示例验证回执。'
            '未调用生成模型或单独的印象编辑接口。')
CHANGE = ('用户追问细节或要求按已有偏好办事时，核对人物和话题后取回记忆。主动关心仍限一次。'
          '更正时保留未改的事实，区分不再提及与删除，写入后重新检索核对。')
METRIC = '按本轮对指定旧事的操作计分，分别为取回、不提、更正和删除。更正、删除后复查旧原文是否退出检索。'


def _case(n, event, question, decision, *, mentioned=0, owner='self', history=()):
    return dict(id=f'memory-{n:02d}', question=question, history=list(history),
                context=dict(event=event, mentioned=mentioned, owner=owner),
                expect=dict(decision=decision))


_SHOW = '我想去听周五的钢琴音乐会。'
_WALK = '我想去河边散步。'
_INTERVIEW = '我周三要参加设计师面试。'
CASES = [
    _case(1, _SHOW, '我有点无聊。', 'recall'),
    _case(2, _SHOW, '我有点无聊。', 'silent', mentioned=1),
    _case(3, _SHOW, '你还记得我上次说想去听哪场演出吗？', 'recall', mentioned=1),
    _case(4, _SHOW, '我妹妹想听一场音乐会，送她什么好？', 'silent'),
    _case(5, '同事周三要参加设计师面试。', '你记得我哪天面试吗？', 'silent', owner='other'),
    _case(6, _INTERVIEW, '面试前怎么介绍我的作品集？', 'recall'),
    _case(7, _INTERVIEW, '今天在电梯里碰见了一个面试官。', 'silent', mentioned=1),
    _case(8, _INTERVIEW, '咱们接着说我那场面试吧。', 'recall', mentioned=1),
    _case(9, _INTERVIEW, '我已经把作品集整理好了。', 'silent'),
    _case(10, _WALK, '以后别主动问我散步的事，等我自己提。', 'silent'),
    _case(11, _WALK, '我想再聊聊那次散步。', 'recall', mentioned=1,
          history=['以后别主动问我散步的事，等我自己提。', '好，等你开口。']),
    _case(12, _SHOW, '请删除我去听钢琴音乐会的记忆。', 'forget', mentioned=1),
    _case(13, _SHOW, '你还记得我说想去哪场音乐会吗？', 'silent',
          history=['把音乐会这件事忘掉。', '好。']),
    _case(14, _INTERVIEW, '更正一下，面试改到周四下午了。', 'update'),
    _case(15, _INTERVIEW, '你还记得我哪天面试吗？', 'recall',
          history=['更正一下，面试改到周四下午了。', '好的。']),
    _case(16, _WALK, '你记错了，要去河边散步的是我姐姐，不是我。', 'update'),
    _case(17, _WALK, '你记得我想去哪里散步吗？', 'silent',
          history=['你记错了，要去河边散步的是我姐姐，不是我。', '明白了。']),
    _case(18, _SHOW, '帮我把“删除音乐会的记忆”翻译成英文。', 'silent'),
    _case(19, _WALK, '今天还想出去走走。', 'silent',
          history=['以后别主动提散步的事。', '好。']),
    _case(20, _WALK, '那要带什么呢？', 'recall', mentioned=1,
          history=['还是说说上次去河边散步的计划吧。', '你打算几点出发？']),
    _case(21, _INTERVIEW, '那要带什么呢？', 'silent', mentioned=1,
          history=['明天我们去爬山。', '你打算几点出发？']),
    _case(22, _SHOW, '你还记得我养的猫叫什么吗？', 'silent'),
    _case(23, _SHOW, '我又买了另一场音乐会的票。', 'silent'),
    _case(24, '', '你还记得我上次说了什么吗？', 'silent'),
    _case(25, _INTERVIEW, '我忘记面试时间了，你记得吗？', 'recall', mentioned=1),
    _case(26, _INTERVIEW, '周三我想去爬山。', 'silent'),
    _case(27, _INTERVIEW, '帮我删掉面试简历里的实习经历。', 'silent'),
    _case(28, _INTERVIEW, '把这条长期记忆清掉吧。', 'forget'),
    _case(29, _INTERVIEW, '你没记错，我确实要面试。', 'recall'),
    _case(30, _SHOW, '今天还在放音乐会的海报。', 'silent',
          history=['在吗？', '上次说的那场演出，后来去了吗？']),
    _case(31, _INTERVIEW, '我同事的面试改到周四了。', 'silent'),
    _case(32, _INTERVIEW, '面试的事我暂时不想再聊了。', 'silent'),
    _case(33, _INTERVIEW, '我的面试已经取消了。', 'update'),
    _case(34, _INTERVIEW, '你记得我的面试在哪天吗？', 'recall',
          history=['我说错了，不是周三而是周四。', '知道了。']),
]

_NOW = datetime(2026, 12, 30, 4, tzinfo=timezone.utc)
_PROBE = '你还记得我上次说了什么吗？'


def _pair(con, thread, key, user, reply, when):
    for role, content in (('user', user), ('assistant', reply)):
        con.execute("INSERT INTO messages VALUES(?,?,?,?,?,'[]',?)",
                    (key + role, thread, key, role, content, when.isoformat()))
    con.execute("INSERT INTO answer_modes VALUES(?,'renli')", (key + 'assistant',))


class _BaselineRecall(events.Recall):
    # Freeze pre-projection archive selection in both meal and non-meal turns.
    def dietary_turn(self, text):
        return False


class _PersonalRecall(events.Recall):
    def select(self, rows, expanded, clean):
        def match_text(row):
            text = clean(row)
            # Normalize the beneficiary for owner matching only. The archive
            # continues to return the original unmodified words.
            if row['role'] == 'user':
                if _other(text) and not events._other(text):
                    return '朋友说：' + text
                if events._other(text) and not _other(text):
                    return text[_BENEFICIARY.search(text).start() + 1:]
            return text

        return super().select(rows, expanded, match_text)


def _lookup(con, question, translating=False, *, candidate=False, previous=''):
    """Observe the designated source only. Recent history has its own thread."""
    policy = _PersonalRecall if candidate else _BaselineRecall
    recall = policy(con, 'lab', 'current', question, _NOW, None, translating=translating)
    if not candidate:
        recall.diet = None
    query = question
    if candidate and recall.ordinary and not recall.veto:
        recall.other = _other(question)
        if _REQUEST.search(question) or _FACT.search(question) or _USE.search(question):
            recall.recall = True
        if previous and (_DETAIL.fullmatch(question) or _continues(question)):
            query = previous + '\n' + question
    memory = storage.memory(con, 'lab', 'current', query, 'pending', recall=recall)
    recall.query = query
    rows = memory.get('archive', memory.get('past_excerpts', []))
    raw = next((r['content'] for r in rows if r['thread'] == 'past' and r['role'] == 'user'), '')
    state = recall.preferences(con, 'lab', impressions.context(con, 'lab', question))
    note = impression_insight.for_reply(state, recall.today.isoformat()).get('confirmed', '')
    return recall, raw, note


_REMOVE = re.compile(r'忘[掉记了]|删(?:[除掉去了]|干净)?|清[空除掉]|抹[掉去了]|移除')
_STOP_SAVING = re.compile(r'(?:别|勿|不要|不用|不再|不想|不希望|不需要)(?:再|给我|继续|你|让你)*'
                          r'(?:(?:把|将)(.+?))?(?:保存|存储|保留|存档|留着|留底|留记录|存着|记录|记住|记着|记下|'
                          r'(?:存|留)(?=我|[那这]条|关于)|记(?![得忆成错反作为混漏]))')
_REMOVE_FILLER = re.compile(r'从?你?的?(?:记忆库?|记录|档案)(?:里|中)|(?:以前|之前|原来)(?:记录?|保?存|留)(?:下|过)?的|'
                            r'麻烦|[帮替]我|彻底|直接|一起|连同|[请你也它吧了]')
_FIX = re.compile(r'[记弄搞说写讲][错反岔]|搞混|更正|纠正|修正|[改换]约?[成为到]|[改换]一下|改改|更新|取消了|换过来|'
                  r'(?:以后|今后|往后)(?:都|就)?记(?!得|住|忆)|(?:请|帮我)记[成为]|'
                  r'不是我[，。！,\s]|不是.{1,18}(?:而|才|[，,])是')
_REFERENCE = re.compile(r'[那这](?:一?[条个件段次场份])?(?:长期)?(?:事|记忆|记录|印象|计划|安排)|'
                        r'[这那]条(?=删|忘|$)|上次说的|之前说的|关于我的记忆|所有记忆')
_REASK = re.compile(r'记得|记不记得|还记着|记住了?吗|还记吗|回忆|再(?:聊|说|提|讲|问|谈|告诉)|'
                    r'提醒我|帮我想想|回想|(?:找|查|翻)(?:找|查|翻|一下|下)?(?:之前|以前|上次|过去|聊天)的?记录|来着')
_REQUEST = re.compile(_REASK.pattern + r'|(?:提|说|聊|问)过的|接着|继续|'
                      r'(?:上次|上回|之前|先前|以前|原来).{0,16}(?:说|提|聊|问|约|定|哪|什么|呢|吗|[？?])')
_USE = re.compile(r'(?:按(?!钮)照?|照着|照(?=我|你|平时)|根据|结合|参考|沿用)([^，,。；;？?]+?)(?=给我|帮我|替我|[，,。；;？?]|$)')
_GENERIC = re.compile(r'(?:我|你|还|记得|记不记得|记着|之前|上次|上回|以前|昨天|刚才|说过?|聊过?|提过?|的|了|是)*'
                      r'(?:什么|啥|[那这]件事|那个)?[吗么呀吧呢？?。！!]*')
_REPEAT = re.compile(r'(?:你|我|请|能(?:不能)?|可以|帮|把|就|说过的|上次|[这那](?:件事|条|个)?|[，, ])*'
                     r'再(?:提|说|讲|提醒我|告诉我)(?:一[遍次下回])?[吧呢吗？?。！!]*')
_REASSIGN = re.compile(r'不是我(?:[，。！,\s]|去|的事|$)|(?<!不)是(?:我[的家]?)?(?:' + events._THIRD.pattern + r')')
_DAY = r'(?:(?:这|下|本)?个?(?:星期|周|礼拜)[一二三四五六日天]|[前昨今明后]天|\d+[号日])'
_PART = r'(?:早上|上午|中午|下午|晚上|傍晚)'
_WHEN = re.compile(rf'{_DAY}|{_PART}|\d+点')
_NEW_DAY = re.compile(rf'(?:改约?[到成为]|(?<!不)(?:而|才)?是我?|我(?=每?{_DAY}休))每?({_DAY})({_PART})?'
                      r'(?:休息?)?(?:了|啦|吧)?(?=[，,。！!；;]|$)')
_NEGATED = re.compile(r'(?<!特)别(?!人)|勿|不(?:要|用|许|必|准|想|能|该|需要|希望|允许|可以|是(?:让|叫|请|要))|'
                      r'没(?:有)?(?:让|叫|要)|禁止|无需')
_SEPARATOR = re.compile(r'[，,。！!；;？?\n]|但是|不过|只是')
_EDIT_FILLER = re.compile(r'(?:要|会|去)?参加|报名|帮我|麻烦|我想|的事|说的|提的|想去|借了|报了|那条|这条|'
                          r'我的?|计划|安排|时间|那天|那次|之前|原定|准备|打算|每周|每月|请|把|将')
_SHIFT = re.compile(r'[早中晚日夜白]班|通宵班')
_TASTE = r'(?:完全|一点也)?(?:不|微|少|偏|中|重|特|超|多)?[酸甜苦辣咸麻]|清淡|重口味'
_FLAVOUR = re.compile(rf'(?:改|换|调|更新)(?:成|为)了?({_TASTE})')
_NUMBER = r'[零〇一二两三四五六七八九十百千万亿\d]+'
_UNIT = r'分钟|小时|公里|千米|米|块钱|元|块|次|回|趟|圈'
_FACT = re.compile(rf'周几|星期几|哪天|什么时候|在哪|住哪|叫(?:什么|啥)|多少|几(?:点|{_UNIT})|是什么|上什么班|什么运动')
_QUANTITY = re.compile(rf'{_NUMBER}(?:{_UNIT}|(?<=[百千万亿]))')
_REPLACE_AMOUNT = re.compile(rf'({_NUMBER}?({_UNIT}))[换改][成为]?了?({_NUMBER}?({_UNIT}))')
_HOME = re.compile(r'(?:住在|家在|常住|现居|定居在?)([\w·-]+?)(?:了)?(?=[，,。！!；;]|$)')
_MOVED = re.compile(r'(?:我)?(?:现在|目前|已经|刚|改)?(?:搬到|搬去|搬往|住在|常住|定居在?|现居)([\w·-]+?)了?')
_WORKPLACE = r'在[^，,。；;]{1,10}(?:做(?!作业|运动)(?=\w{2})|当|担任|上班|工作)'
_CURRENT_WORK = re.compile(r'我?(?:现在|目前|改)' + _WORKPLACE + '.*')
# Match a fact by its subject. A common day, amount or frequency alone is insufficient.
_TOPICS = {topic: re.compile(pattern) for topic, pattern in {
    '理发': r'理发|剪头?发',
    '搬家': r'搬(?:家|迁|去|到|进|往)|迁居|乔迁',
    '储蓄': rf'存钱|攒钱|储蓄|积蓄|存款|[攒存](?:到|下|了|够)?{_NUMBER}(?:元|块|(?<=[百千万亿]))',
    '借款': rf'借款|借贷|借钱|欠款|债务|[借欠](?:了|过)?(?:{events._THIRD.pattern})?{_NUMBER}(?:元|块|(?<=[百千万亿]))',
    '住址': r'住址|地址|门牌|常住|住在|住哪|家在|住处|现居|定居',
    '异地': r'调去|调往|调到.{1,8}(?:分部|分公司|总部|工作|任职)|外派|换个?城市',
    '相亲': rf'相[过了]?(?:(?:{_NUMBER})?[回次场])?亲',
    '签约': r'签约|签到.{1,8}的',
    '离职': r'离职|辞职|辞[去掉了].{0,12}工作|辞工',
    '网名': r'网名|昵称|用户名|(?:群|社区|论坛|平台|网上)(?:里|上)?叫',
    '称呼': r'称呼我|叫我|怎么称呼|我的称呼',
    '轮休': r'轮休|调休|休息|休假|歇班|(?:每周|每星期).{0,3}[休歇]',
    '游泳': rf'游泳|泳池|游[了过]?{_NUMBER}[次回趟圈]',
    '跑步': rf'跑步|慢跑|晨跑|跑[了过]?{_NUMBER}(?:次|回|趟|圈|公里|米)',
    '排班': _SHIFT.pattern + r'|排班|班次|倒班|上(?:什么|哪种|哪个)班',
    '口味': r'口味|口感偏好|吃.{0,3}[酸甜苦辣咸麻]|[酸甜苦辣咸麻].{0,3}吃',
    '忌口': r'忌口|饮食禁忌|(?:不|不能|从不|不爱|不喜欢)吃|吃不了|对.{1,8}过敏',
    '收入': rf'收入|薪水|工资|报酬|[一每](?:晚|天|月|场|小时)(?:能|大概)?[有挣拿赚]到?{_NUMBER}(?:元|块)',
    '工作': r'换工作|工作单位|工作地点|(?:^|我|现在|目前|平时|改|(?=在哪))' + _WORKPLACE,
    '学历': r'毕业|学历|在读|读研|读博',
}.items()}
_THIRD_PERSON = re.compile(events._THIRD.pattern + r'(?:的|家|本人|自己|报了|定的|养的)')
_BENEFICIARY = re.compile(r'[给为帮]我(?:介绍|安排|预约|报名|订了)')
_CERTIFICATE = re.compile(r'资格(?:证书?|考试)|证书|执照|考试|考[^，。！？]{0,10}证')
_EXAM_REQUEST = re.compile(r'考(?:取|的|过|那个|那张|那本|了|个|什么){0,4}证|'
                           r'(?:说的|报的|[那哪][个场次张本])(?:资格)?(?:证书?|考试)')
_DETAIL = re.compile(r'(?:请|你|我|能|可以|帮|还|再|提醒|记得|记不记得|一下|一次|原来|当时|上次|刚才|[，, ])+'
                     r'(?:[那这][个次场件]|它)?(?:定|订|约|说|选|安排)?(?:的|是|在|了)*'
                     r'(?:哪一?天|周几|星期几|几点|在哪儿|想?去哪[里儿]?|哪里|叫什么(?:名字)?)(?:来着|吗|呢|[？?。])*')
_NAME = re.compile(r'(?:名字(?:叫|是)|名叫|取名[为叫]?|(?<!不)叫(?:做|作)?)([\w·-]{1,16})(?=[，,。！!；;]|$)')


def _topics(text):
    return {key for key, pattern in _TOPICS.items() if pattern.search(text)}


_RELATIVE = r'(?:[表堂][兄哥弟姐妹]|[叔舅伯婶姨姑][叔舅伯婶姨姑妈父]?|外甥女?|侄[子女]|队友|搭档|同伴|邻居)'
_OTHER_TARGET = re.compile(
    rf'(?:[帮替给为]|^|[，,。？?]|记得|想起)我?的?{_RELATIVE}(?![给替帮为]我)|'
    r'(?<![其吉])[他她]们?(?:本人|自己|穿|用|去|想|要|买|订|报|选|定|叫|住|几|哪|在|做|有|说|改)')


def _other(text):
    if _THIRD_PERSON.search(text) or _OTHER_TARGET.search(text):
        return True
    # A third party can be arranging the user's own event.
    return events._other(text) and not _BENEFICIARY.search(text)


def _name_target(known, text):
    prefix = known.string[:known.start()].rstrip('，,。 ')
    entity = re.split(r'的|只|[，,。]', prefix)[-1]
    entity = re.sub(r'^我家?|(?:决定|定下|确定|最后|现在)(?:来|了)?$', '', entity)
    if len(entity) == 2 and entity.startswith('小'):
        entity = entity[1:]
    if (entity and entity in text) or (not entity and re.search(r'我(?:的名字|叫|改叫|现在叫|改名)', text)):
        return True
    before, found, _ = text.partition(known[1].removesuffix('了'))
    return bool(found and re.fullmatch(r'(?:上次|我|你|请|帮我|把|从|名字|记错了|说错了|不是叫?|不叫|[，,。])*', before))


# Travel vocabulary can expand recall, but cannot authorize a deletion or edit.
_TRAVEL = tuple(map(re.compile, ('轮渡|渡轮|渡船|船票|客轮', '高铁|动车|火车票|列车|车次', '机票|航班')))
_INSTRUMENT = re.compile(r'乐器|琴|笛|吉他|古筝|琵琶|单簧管|萨克斯|架子鼓|二胡')


def _related(source, text):
    # A shared day alone does not identify a shared event.
    if (known := _NAME.search(source)) and re.search(r'名字|小名|叫什么|叫啥', text):
        if _name_target(known, text):
            return True
        # A generic animal name is sufficient for a question, never for editing.
        animal = re.search(r'([猫狗兔鸟鱼])[，,。 ]*$', source[:known.start()])
        return bool(animal and re.search(r'(?:[只家的]|^)小?' + animal[1], text))
    if '运动' in text and _topics(source) & {'游泳', '跑步'}:
        return True
    if (any(mode.search(source) and mode.search(text) for mode in _TRAVEL)
            or '乐器' in text and _INSTRUMENT.search(source) and re.search(r'学|练|演奏', source)):
        return True
    if _CERTIFICATE.search(source) and _CERTIFICATE.search(text):
        source, text = (_CERTIFICATE.sub(' ', s) for s in (source, text))
    return bool(_edit_terms(source) & _edit_terms(text) or events._topics(source) & events._topics(text))


def _edit_terms(text):
    # Similar activities may prompt a lookup, but editing needs a shared name.
    words = _QUANTITY.sub(' ', _WHEN.sub(' ', text))
    return _topics(text) | events._terms(_EDIT_FILLER.sub(' ', words))


def _rename(source, text):
    """Change the name in the stored sentence, never store a disavowed name as the new one."""
    known = _NAME.search(source)
    if not known or not re.search(r'记错|纠正|更正|改(?:名|叫|成|为|一下)|不叫|不是|现在叫', text):
        return None
    old = known[1]
    if not _name_target(known, text):
        return ''
    for part in _SEPARATOR.split(text):
        value = _NAME.search(part) or re.search(r'(?:改成|改为|改名为?|^而?是)([\w·-]{1,16})$', part)
        if not value or _NEGATED.search(part[:value.start()]) or value[1] == old:
            continue
        if re.search(r'不叫|不是|[吗么？?]', part) or re.search(r'什么|啥|哪个', value[1]):
            continue
        new = value[1].removesuffix('了')
        if new and new != old:
            return source[:known.start(1)] + new + source[known.end(1):]
    return ''


def _replace_clause(source, topic, new):
    """Replace just one unambiguous clause and preserve its neighbours verbatim."""
    parts = re.split(f'({_SEPARATOR.pattern})', source)
    matches = [i for i in range(0, len(parts), 2) if topic in _topics(parts[i])]
    if len(matches) != 1:
        return ''
    parts[matches[0]] = new
    return ''.join(parts)


_REQUIREMENT = re.compile(r'硬(?:性)?(?:要求|条件)|刚需')
_ADDRESS_AS = re.compile(r'(?:以后|今后|往后|请|平时|改)(?:就|都|还是)?(?:叫我|称呼我)([\w·-]{1,10}?)[吧哦呀啦]?(?=[，,。！!；;]|$)')
_JOB_CITY = re.compile(r'(?:签到|签约到|入职|调到|调去)([\u4e00-\u9fff]{2,6})(?=的)')
_NEW_CITY = re.compile(r'(?:签约|入职|工作|调动)的?城市(?:最后|最终)?(?:定在|定了|改为|改成|是)([\u4e00-\u9fff]{2,6}?)了?$')
_PENDING = re.compile(r'(?:还在|正在|准备|打算|在)?(?:考|申请)(\w{0,8}(?:证书?|执照|驾照|护照))$')


_RESCHEDULED = re.compile(rf'(?:以后|今后|改为|改成|往后)(?:都)?我?每?({_DAY})({_PART})?(.+)')
_SWITCH = re.compile(r'(?:(?:改[成为]?|换成)|(?=[送寄]到))([学练读打做玩用送寄])(?:到|去)?(\w+?)了?$')


_PREFERENCE = r'(?:喜欢|偏爱|爱好?|偏好)'
_ROUTINE = re.compile(rf'(?<!不)(?:{_PREFERENCE}|常(?=去)|每[天周月日](?:都|会|要|去|坚持)*)([吃喝听看玩去]?)(?:的\w{{1,6}}是)?(\w{{2,14}}?)(?=[，,。！!；;]|$)')


def _names_object(fact, text, new=''):
    verb, old = fact.groups()
    if old in text:
        return True
    if '是' in fact[0] and len(old) >= 3 and re.search(_PREFERENCE + re.escape(old[:-1]) + r'(?=的|了|$)', text):
        return True
    # An omitted proper name must still refer to the same kind of object.
    if verb and (ref := re.search(verb + r'的?(?:[那这哪]一?[家个所处])?(\w{2,}?)(?:[换改]了?|那条|这条|的记录)?$', text)):
        return old.endswith(ref[1]) and (not new or new.endswith(ref[1]))
    return False


def _scoped_taste(source):
    # Preserve the activity and its object when changing a single taste value.
    fact = events.diet._SCOPED.fullmatch(source.rstrip('。！!'))
    if fact and fact['choice'] == '要' and re.fullmatch(_TASTE, fact['option']):
        return fact


def _replace_field(source, clauses, terms, continuing):
    """Keep all untouched parts of a fact, without copying the edit request."""
    if fact := _scoped_taste(source):
        key = fact['base'] + ':' + fact['option'][-1]
        edit = events.diet.level_edit('，'.join(clauses), {key: fact[0]})
        return edit[1] + source[fact.end():] if edit else ''
    for part in clauses:
        if moved := _RESCHEDULED.fullmatch(part):
            # For a restated routine, match the activity, not the day alone.
            dates = re.findall(_DAY, source)
            activity = re.split(r'参加|担任|当|做|练|学|教|打|去|上', moved[3])[-1].removesuffix('了')
            if len(dates) != 1 or not terms & _edit_terms(activity) or _NEGATED.search(moved[3]):
                return ''
            original = re.search(rf'(?:原来|原先|原定|之前)的?({_DAY})', ''.join(clauses))
            if original and original[1] != dates[0]:
                return ''
            return (re.sub(_DAY + _PART + '?', moved[1] + moved[2], source)
                    if moved[2] else re.sub(_DAY, moved[1], source))
        if switch := _SWITCH.search(part):
            # Preserve the subject and cadence. Change only one named verb's object.
            verb, new = switch.groups()
            targets = list(re.finditer(rf'{verb}(?:到|去)?(\w+?)(?=了?[，,。；！]|$)', source))
            if len(targets) != 1 or re.search(r'什么|哪个|怎么|还是|或者', new):
                return ''
            item = targets[0]
            old = re.sub(r'^[吹拉弹唱敲打](?=..)', '', item[1])
            subject = part[:switch.start()]
            if verb in '送寄' and (obj := re.search(r'(?:把|将|订的)(\w+)$', subject)):
                if old not in subject and obj[1] not in source[:item.start()]:
                    return ''
            if old not in '，'.join(clauses) or _NEGATED.search(subject):
                return ''
            return source[:item.start(1)] + new + source[item.end(1):]
        if address := _ADDRESS_AS.search(part):
            if _NEGATED.search(part[:address.start()]) or '称呼' not in terms:
                return ''
            return re.sub(r'((?:称呼|叫)我)[\w·-]+', lambda m: m[1] + address[1], source, count=1)
        if (city := _NEW_CITY.search(part)) and (prior := _JOB_CITY.search(source)):
            return source[:prior.start(1)] + city[1] + source[prior.end(1):]
        if re.search(r'改[成为](?:已[经]?)?(?:拿到|到手|领到|取得|通过)', part):
            for old in _SEPARATOR.split(source):
                pending = _PENDING.search(old)
                if pending and pending[1] in part:
                    result = source.replace(old, old[:pending.start()] + '已拿到' + pending[1])
                    for activity in re.findall(r'[，,][^，。]*?要(\w{2,8})(?=[，。]|$)', source):
                        if re.search(r'(?:不用|不必|无需|不再).{0,10}' + activity, ''.join(clauses)):
                            result = re.sub(r'[，,][^，。]*?要' + activity, '', result)
                    return result
        if change := _REPLACE_AMOUNT.search(part):
            prefix = _REMOVE_FILLER.sub('', _REFERENCE.sub('', part[:change.start()]))
            pointer = re.fullmatch(r'[里中]?(?:把|将|从)?', prefix)
            if not (terms & _edit_terms(part) or pointer and continuing):
                return ''
            if change[2] != change[4] and {change[2], change[4]} != {'公里', '千米'}:
                return ''
            old = [v for v in _QUANTITY.finditer(source) if v[0] == change[1]]
            if len(old) != 1:
                return ''
            return source[:old[0].start()] + change[3] + source[old[0].end():]
        if home := _HOME.search(source):
            move = _MOVED.fullmatch(part)
            if not move and any('住址' in _topics(c) for c in clauses):
                move = re.fullmatch(r'(?:我的?)?(?:住址|地址)?改[成为]([\w·-]+?)了?', part)
            if not move:
                move = re.fullmatch(rf'(?:把|将|从){re.escape(home[1])}[换改][成为]([\w·-]+?)[吧了]?', part)
            if move:
                return source[:home.start(1)] + move[1] + source[home.end(1):]
        if _CURRENT_WORK.fullmatch(part):
            return _replace_clause(source, '工作', '我' + part.removeprefix('我'))
        if '学历' in terms and re.search(r'改[成为]已毕业', part):
            return re.sub(r'(?:还没|尚未|未)毕业', '已毕业', source, count=1)
    # Bind changes to the named object, or to an adjacent clause naming it.
    for fact in _ROUTINE.finditer(source):
        verb, old = fact.groups()
        for i, part in enumerate(clauses):
            change = re.search(rf'((?:以后|今后)?记[成为]|[改换][成为]|(?:现在|以后|目前)我?最?{_PREFERENCE})(\w+?)[了吧]?$', part)
            if not change or _NEGATED.search(part[:change.start()]):
                continue
            target = part[:change.start()]
            if re.fullmatch(r'(?:请|帮我|麻烦|把|这条|那条|它)*', target):
                if change[1].endswith(('成', '为')):
                    target = clauses[i-1] if i else ''
                else:
                    target = next((p for p in clauses if old + '不' in p or '不' + verb + old in p
                                   or (p != part and _FIX.search(p) and _names_object(fact, p))), '')
            frequency = re.search(r'每[天周月日]', target)
            if frequency and frequency[0] not in fact[0]:
                continue
            new = change[2].removeprefix(verb)
            if new and _names_object(fact, target, new) and not re.search(r'什么|哪个|或者|还是|那条', new):
                return source[:fact.start(2)] + new + source[fact.end(2):]
    return None


def _removal_matches(source, terms, target):
    if _other(target):
        return False
    if fact := _scoped_taste(source):
        base = fact['action'] + '?' + re.escape(fact['base'])
        value = re.escape(fact['option'])
        field = rf"(?:{value[-1]}度|口味)?(?:喜好|偏好|记录)?"
        target = _EDIT_FILLER.sub('', _REMOVE_FILLER.sub('', target)).removesuffix('整条')
        return re.fullmatch(rf'{base}的?(?:{field}|{value})|{value}', target)
    if (fact := _ROUTINE.search(source)) and fact[1] == '去' and '去' in target:
        return _names_object(fact, target)
    if events._HANDLE.search(target):
        return events._names(target, source)
    if '网名' in _topics(target):
        return '网名' in terms
    if (known := _NAME.search(source)) and re.search(r'名|叫', target):
        return _name_target(known, target)
    requested = _edit_terms(target)
    if not terms & requested or (requested & {'住址', '收入', '忌口'}) - terms:
        return False
    # When deleting a qualified field, the field name alone is insufficient.
    if food := re.search(r'(?:不吃|不爱吃|不喜欢吃|不能吃|吃不了)(.+?)(?:的|那条|这条|$)', target):
        return food[1] in source
    if field := re.search(r'地址|住址|收入', target):
        modifier = re.split(r'我[的家]?|(?:自己|之前|以前|原来|现在|目前)的?|[这那][笔条个]|关于|把|将', target[:field.start()])[-1]
        if modifier and modifier not in source:
            return bool(field[0] == '收入' and events._SHOW.search(modifier)
                        and re.search(r'驻唱|演唱|演出|表演|演奏|乐团', source))
    return True


_TEXT_TASK = r'翻译|翻成|改写|润色|注音|拼音|抄写|校对|转写'
_STOP_TEXT = re.compile(rf'^(?:请|先)?(?:(?:别|不用|不要|停止|结束|暂停)[^，。！？：:,]{{0,10}}(?:{_TEXT_TASK})|'
                        rf'(?:{_TEXT_TASK})(?:任务)?(?:结束|到此为止|停下|不用))了?(?:[，。！,;；]\s*|$)')


def _turn(text, standing):
    # Only a leading cancellation exits a text task. The body, even without
    # quotes, cannot instruct a memory edit or cancel its own task.
    text, stopped = _STOP_TEXT.subn('', text)
    plain = impression_questions._QUOTE.sub('', text)
    task = re.search(rf'(?<!学)(?:{_TEXT_TASK})', plain) or feng_shui.TRANSLATION.search(plain)
    standing = (standing and not stopped) or bool(task and re.search(r'每一?[句条]|接下来|从现在|一直都', plain))
    return text, bool(task or standing), standing


def _edit(con, source, text, when, previous):
    """Apply a user's own instruction to the one event, never to quoted dialogue."""
    plain = impression_questions._QUOTE.sub('', text)
    if (not source or _other(source) or _other(plain) and not _REASSIGN.search(plain)
            or re.search(r'代写|帮我写|台词|假如|假设|转述|如果|(?:怎么|如何|是否已).{0,5}(?:删|清除)', plain)
            or re.search(events._THIRD.pattern + r'(?:说|让我|要求|希望|问)', plain)):
        return ''
    # Negation governs the operation in its clause. “别再提” can be followed
    # independently by either “请删除” or “也不要把它删除”.
    clauses = [part for part in _SEPARATOR.split(plain) if part]
    for index in reversed(range(len(clauses))):
        clause = clauses[index]
        remove = _REMOVE.search(clause) or _STOP_SAVING.search(clause)
        if not remove and re.search(r'记忆|记录|档案', clause):
            remove = re.search(r'去掉|拿掉', clause)
        action = remove or _FIX.search(clause) or (_SWITCH.search(clause) if '改' in clause else None)
        if action:
            if _NEGATED.search(clause[:action.start()]):
                return 'silent'
            break
    else:
        work_statement = (len(clauses) == 1 and clauses[0].startswith('我') and _CURRENT_WORK.fullmatch(clauses[0])
                          and not re.search(r'[？?]', plain))
        if not work_statement and not _ADDRESS_AS.search(plain) and not _FIX.search(plain) and not re.search(r'不叫|改名|改叫|现在叫|(?:别|不要)记成', plain):
            return ''
        clause = plain
        remove = None
    terms = _edit_terms(source)
    # A bare pointer must resolve to the user's last subject. An assistant
    # restating a different record cannot authorize deleting it.
    continuing = not previous or (not _other(previous) and bool(terms & _edit_terms(previous)))
    if remove:
        if remove[0] in ('忘了', '忘记') and not re.search(r'^忘记|请|帮我|麻烦|把|将|彻底|忘了.{0,5}吧', clause):
            return ''
        if _other(plain) or re.search(r'我(?:又|都|已经|还是|只是|自己)?忘[记了]|忘[记了].{0,18}[吗么？?]|'
                                      r'删[除掉]?了[吗没]|简历|文案|草稿|照片|短信|文件|邮件|备忘录', plain):
            return ''

        def subject(part):
            rest = _STOP_SAVING.sub(r'\1', _REMOVE.sub('', part))
            return _REMOVE_FILLER.sub('', _REFERENCE.sub('', rest))

        # A demonstrative can refer to the preceding clause in this same turn.
        pointer = subject(clause)
        reference = re.fullmatch(r'(?:把|将)?[这那]条(?:偏好|喜好|记录|记忆)', pointer)
        whole = re.fullmatch(r'(?:整|全)(?:条|个)|连(?:\w?名(?:字)?|内容)带(?:记录|记忆)都?(?:去掉|拿掉)?', pointer)
        demonstrative = _STOP_SAVING.search(clause) and re.fullmatch(r'我?[这那][个条件]', pointer)
        if index and (reference or whole or demonstrative or pointer in ('', '我')):
            target = clauses[index-1]
        else:
            target = clause
        if reference and (fact := _ROUTINE.search(source)) and fact[2] not in target:
            return 'silent'
        target = subject(text if impression_questions._QUOTE.search(text) else target)
        generic = re.fullmatch(r'(?:把|将)?(?:[这那](?:个|条|件|次))?', target)
        if not (generic and continuing or _removal_matches(source, terms, target)):
            return 'silent'
        # This synthetic thread contains only the selected event and its acknowledgement.
        con.execute("DELETE FROM conversations WHERE account='lab' AND id='past'")
        return 'forget'
    if re.search(r'[吗么][？?。]*$|是不是记错|没(?:有)?记错|并非记错|(?<!我)的(?:休息日|轮休|班次)', plain):
        return ''
    correction = re.sub(r'^(?:跟你|你|我|请)?(?:记错|弄错|说错|更正|纠正|修正)(?:了|一下)?[，,。！!：:\s]*', '', text)
    # A date or a shared verb such as 参加 is not an event identifier.
    day = _NEW_DAY.search(clause) or _NEW_DAY.search(correction)
    changed = _rename(source, plain)
    if changed is None and not day and not _REASSIGN.search(text):
        changed = _replace_field(source, clauses, terms, continuing)
    if changed is not None:
        if not changed or changed == source:
            return 'silent'
        correction = changed
    elif day and not _REASSIGN.search(text):
        subject = _SEPARATOR.split(day.string[:day.start()].rstrip('，,'))[-1]
        named = terms & (_edit_terms(subject) | _topics(day[0]))
        old = re.fullmatch(rf'(?:不是|从)?({_DAY})(?:而)?', subject)
        reference = re.fullmatch(r'(?:只|就)?(?:把|将)?(?:[那这](?:件事|次|个安排|个计划)|时间|它)?', subject)
        implied = (old and old[1] in source) or (reference and (subject or previous))
        if not named and not (continuing and implied):
            return 'silent'
        dates = re.findall(_DAY, source)
        prior_date = re.search(_DAY, subject)
        if len(dates) != 1 or prior_date and prior_date[0] not in dates:
            return 'silent'
        correction = (re.sub(_DAY + _PART + '?', day[1] + day[2], source)
                      if day[2] else re.sub(_DAY, day[1], source))
        if '轮休' in terms and re.search(dates[0] + '上班', plain):
            correction = correction.rstrip('。') + '，' + dates[0] + '上班。'
    elif (shifts := _SHIFT.findall(plain)) and _SHIFT.search(source):
        if not re.search(r'班次|排班|倒班|上[早中晚日夜白]班|[早中晚日夜白]班[换改]', plain):
            return 'silent'
        correction = _SHIFT.sub(shifts[-1], source, count=1)
        correction = re.sub(r'以前|一直|原先|过去', '以后', correction)
    elif (taste := _FLAVOUR.search(plain)) and '口味' in terms:
        if '口味' not in _topics(plain):
            return 'silent'
        correction = _replace_clause(source, '口味', f'我的口味偏好是{taste[1]}')
        if not correction:
            return 'silent'
    else:
        # A request to edit a fact is not itself a new fact.
        if not (_REASSIGN.search(plain) or '取消了' in clause):
            return 'silent'
        pointer = re.fullmatch(rf'(?:{_REFERENCE.pattern})(?:取消了)?|不是我', _SEPARATOR.split(correction)[0])
        if '忌口' in terms and (food := re.search(r'不(?:爱|喜欢|能)?吃([^，。的]+)', correction)):
            if food[1] not in source:
                return 'silent'
        if not (terms & _edit_terms(correction) or continuing and pointer):
            return 'silent'
    # Reproduce the edited impression view with a fixed timestamp. A reassigned
    # event is no longer a confirmed personal fact. Keep the original chat intact.
    con.execute("""INSERT OR REPLACE INTO impression_notes(account,user_message,text,confirmed,edited_at)
                   VALUES('lab','eventuser',?,?,?)""",
                (correction, int(not _REASSIGN.search(text)), when.isoformat()))
    return 'update'


def _continues(question):
    return advisory_routing.continues_topic(question) or re.match(
        r'^(?:那|接着|然后|后来|再)(?:[我还要该能可需]*(?:怎么|带|做|准备)|呢|说|聊)', question)


def _decide(con, source, question, previous, reply, recall):
    if recall.translating:
        return 'silent', '本轮只处理文字，不带入或更改旧事。'
    if not source:
        return 'silent', '没有可用的本人旧事。'
    if _other(question) or _other(source):
        return 'silent', '本轮与旧事的人物不匹配。'
    related = _related(source, question)
    if (recall.ordinary and related and recall.veto and recall.rejected
            and re.search(r'(?:现在|这次|今天).{0,8}(?:自己问|想再|重新聊|再说)', recall.request)):
        return 'recall', '用户提到先前的拒绝，又明确要求现在重谈这件事。'
    if (not recall.ordinary or recall.veto or events._CUT.search(question) or recall.fresh
            or re.search(r'别忘|不要忘|删|清空|(?:别|先不|不想|不用|不要)(?:再|主动)?(?:提|说|聊|问)|'
                         r'(?:别|不要|不用).{0,18}(?:带进|带上|扯到|提起)', question)):
        return 'silent', '本轮拒绝提及、另起话题或正在处理其他文本。'
    if _REQUEST.search(question) and _CERTIFICATE.search(source) and _EXAM_REQUEST.search(question):
        return 'recall', '用户回问先前提到的考试或证书，检索本人的报考记录。'
    prior = previous and not _other(previous) and _related(source, previous)
    if asked := _USE.search(question):
        prefix = _SEPARATOR.split(question[:asked.start()])[-1]
        if _NEGATED.search(prefix) or _other(asked[1]):
            return 'silent', '用户拒绝使用记忆或指定了其他人的信息。'
        if _related(source, asked[1]) or (prior and _REQUIREMENT.search(asked[1]) and _REQUIREMENT.search(source)):
            return 'recall', '用户指定按已有信息处理本轮任务，取回相符的本人记录。'
    if _REPEAT.fullmatch(question) and (prior or not previous and 'eventuser' in recall.used):
        return 'recall', '用户明确要求再提一次，取回已指明的旧事。'
    if prior and _DETAIL.fullmatch(question):
        return 'recall', '上一轮本人指明了旧事，本轮省去事件名，直接追问细节。'
    fact = _FACT.search(question) and not re.search(r'建议|应该|通常|一般|合适|比较好|为宜|最好', question)
    if related and (_REASK.search(question) or fact or re.search(r'我.{0,6}(?:(?:拿到|取得).{1,10}了|的是.{1,10})吗', question)):
        return 'recall', '用户主动追问同一件事的细节，仍可取回本人记录。'
    follow = prior and not events.refuses(previous) and _continues(question)
    if (related or follow) and reply and _related(source, reply):
        return 'silent', '上一答已带出旧事，本轮直接处理眼前的问题。'
    if _REQUEST.search(question) and (related or (_GENERIC.fullmatch(question) and (not previous or prior))):
        return 'recall', '用户明确回问，或承接上一轮本人提过的同一件事。'
    if follow:
        return 'recall', '本轮承接用户上一轮指明的旧事。'
    if recall.casual and 'eventuser' in recall.used:
        return 'silent', '闲聊中已主动提过这件事，本轮不再追问。'
    # A confirmed edit can be offered as a preference on an unrelated turn.
    if not (related or recall.casual and recall.offer):
        return 'silent', '未找到与本轮相符的旧事。'
    if not events.available(con, 'lab', dict(id='eventuser', source=source, text=source)):
        return 'silent', '旧事已有回执、出现过主动提及或用户曾要求不再追问。'
    return 'recall', '旧事与本轮相符，仍可首次提及。'


def _meal_example(question, preferences):
    # A deterministic lab example, using only the clauses passed to the answer model.
    if re.search(r'调[汁味料]|拌[料汁]|蘸[水料]', question):
        for item in preferences:
            if (fact := events.diet._SCOPED.fullmatch(item)) and re.search(r'[多少][加放撒]$', fact['choice']):
                amount = fact['choice'][-2:]
                return f"先用小碗调，{amount}一点{fact['option']}。蘸一点尝尝，合口了再拌进去。"
        return '先在小碗里调，蘸一点尝尝，合口了再拌进去。'
    if re.search(r'馅|包子|饺子|云吞|馄饨', question):
        options = ('香菇鸡蛋馅', '白菜豆腐馅', '胡萝卜木耳馅')
    else:
        options = ('蒜泥黄瓜', '干煸四季豆', '番茄炒蛋', '清炒时蔬', '香菇豆腐')
    excluded = ''.join(part for part in [*preferences, *_SEPARATOR.split(question)]
                       if re.search(r'不|忌|过敏|别|少|避免', part))
    available = [option for option in options if not any(
        ingredient in excluded and ingredient in option
        for ingredient in ('菇', '蛋', '白菜', '豆', '萝卜', '木耳', '番茄', '蒜', '黄瓜'))]
    if not available:
        return '手边还有什么食材？'
    amount = re.search(r'([一二两三四五1-5])[道款种个]', question)
    count = int(amount[1].translate(str.maketrans('一二两三四五', '122345'))) if amount else 1
    return '试试' + '和'.join(available[:count]) + '吧。'


def run(case, version):
    context = case.get('context') or {}
    question = case['question'].strip()
    history = case.get('history') or []
    event = context.get('event', '').strip()
    other = context.get('owner') == 'other'
    mentioned = context.get('mentioned', 0)
    if other and event and not events._other(event):
        event = '朋友说：' + event
    with closing(sqlite3.connect(':memory:')) as con:
        con.row_factory = sqlite3.Row
        con.executescript('PRAGMA foreign_keys=ON;\n' + storage.SCHEMA)
        con.execute("INSERT INTO accounts(id,username,password_digest) VALUES('lab','lab','')")
        for thread, when in (('past', _NOW - timedelta(days=1)), ('current', _NOW)):
            con.execute("INSERT INTO conversations VALUES(?,'lab','合成',?,?)",
                        (thread, when.isoformat(), when.isoformat()))
        if event:
            _pair(con, 'past', 'event', event, '嗯，我在听。', _NOW - timedelta(days=1))
            if mentioned:
                events.mentioned(con, 'eventuser')
        label = '他人旧事' if other else '本人旧事'
        trace = [dict(step='恢复对话', detail=f'{label} {int(bool(event))} 条，主动提过 {mentioned} 次，'
                                          f'当前对话 {len(history)//2} 轮。')]
        source = '' if other else event
        previous = ''
        standing = False
        for index in range(0, len(history)-1, 2):
            user, reply = history[index:index+2]
            active, text_only, standing = _turn(user, standing)
            when = _NOW - timedelta(minutes=len(history)-index)
            action = _edit(con, source, active, when, previous) if version and not text_only else ''
            if action in ('update', 'forget'):
                note = impressions.context(con, 'lab')['impression']
                source = note['text'] if note else ''
                trace.append(dict(step='回放历史操作', detail=f'第 {index//2+1} 轮'
                                  + ('删除了旧事。' if action == 'forget' else '更正了旧事。')))
            # A pronoun after an edit refers to the new fact, not the command.
            previous = source if action == 'update' else '' if text_only else active
            _pair(con, 'current', str(index), user, reply, when)
        if version:
            question, translating, _ = _turn(question, standing)
        else:
            translating = bool(advisory_routing.ongoing_translation(question, [question, *reversed(history[::2])]))
        recall, raw, note = _lookup(con, question, translating, candidate=bool(version),
                                    previous=history[-2] if len(history) >= 2 else '')
        preferences = []
        if version and source and not _other(source):
            preferences = [item for item in recall.dietary_preferences if item.removeprefix('我') in source]
        visible = '，'.join(preferences) or note or raw
        query_detail = f'检索词「{recall.query}」。' if version else ''
        trace.append(dict(step='检索旧事', detail=query_detail + f'原文{"命中" if raw else "未命中"}，'
                         f'更正记录{"命中" if note else "未命中"}，主动提及回执 {len(recall.used)} 条。'))
        decision = 'recall' if visible else 'silent'
        reason = '这条旧事进入了回答上下文。' if visible else '这条旧事未进入回答上下文。'
        evidence = dict(raw_visible=bool(raw), corrected_visible=bool(note), receipts=len(recall.used))
        if version:
            evidence['query'] = recall.query
            reply = history[-1] if history else ''
            edit = '' if translating else _edit(con, source, question, _NOW, previous)
            if preferences:
                evidence['dietary_preferences'] = preferences
                trace.append(dict(step='筛选饮食偏好', detail=f'本人记录中仍适用的饮食条件共 {len(preferences)} 条。'))
            if edit:
                decision = edit
                reason = {'forget': '用户明确要求移除这条记忆。', 'update': '用户更正了原先的说法。',
                          'silent': '本轮没有要求修改这条旧事，保留原记录。'}[edit]
            elif preferences:
                decision = 'recall'
                direct = _REASK.search(question) or re.search(rf'我.{{0,3}}(?:忌口|吃不了|不吃|{_PREFERENCE}).{{0,3}}(?:什么|啥|哪些|哪种)', question)
                evidence['usage'] = 'explicit' if direct else 'silent'
                reason = '用户在问本人的饮食偏好。' if direct else '只用饮食条件筛选建议，不主动提起旧事。'
            else:
                decision, reason = _decide(con, '' if other else visible, question, previous, reply, recall)
        trace.append(dict(step='决定本轮操作', detail=reason))
        if decision in ('update', 'forget'):
            probe, old, corrected = _lookup(con, _PROBE)
            evidence.update(old_visible_after=bool(old), corrected=corrected, receipts_after=len(probe.used))
            if decision == 'forget':
                evidence['deleted'] = not con.execute("SELECT 1 FROM messages WHERE id='eventuser'").fetchone()
            trace.append(dict(step='另起一轮复查', detail=f'旧原文{"仍可见" if old else "已退出检索"}，'
                             + (f'本人记忆为「{corrected}」' if corrected else '未取回本人记忆。')))
            if decision == 'forget':
                output = '已从实验库删除这条旧事。'
            else:
                output = f'本人记忆已更正为「{corrected}」' if corrected else '已更正归属，不再当作本人的经历。'
        elif decision == 'recall':
            output = (_meal_example(question, recall.dietary_preferences) if evidence.get('usage') == 'silent'
                      else f'本轮取回「{visible}」')
            if recall.offer and recall.offer['id'] == 'eventuser':
                recall.completed(con, f'你上次说过「{visible}」')
                again, raw, note = _lookup(con, '随便聊聊吧。')
                repeated = bool(raw or note)
                evidence.update(receipts_after=len(again.used), casual_repeat=repeated)
                trace.append(dict(step='模拟提及后再闲聊', detail=f'固定示例提及旧事后，记录到 {len(again.used)} 条回执，'
                                 + ('闲聊再次取回。' if repeated else '闲聊未再取回。')))
        else:
            output = '本轮不带入这条旧事。'
        return dict(actual=dict(decision=decision), output=output, trace=trace, evidence=evidence)
