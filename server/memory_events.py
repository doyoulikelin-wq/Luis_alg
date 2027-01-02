"""Keep unsolicited callbacks separate from deliberate recall in the App."""
from datetime import date, datetime, timedelta
import re
from collections import defaultdict

import advisory_routing
import dietary_preferences as diet
import feng_shui
import impression_insight as insight
import impression_questions as questions
import light_dialogue
import storage as db


# Source limits govern retrieval. A request not to mention something only
# governs the response, and a quoted instruction belongs to the material.
_CURRENT = (r'(?:本(?:轮|条|次|段)|这一?(?:轮|条|段|句话|句|次|份)|当前|眼前|下面|以下|上面)'
            r'(?!(?:的)?(?:会话|对话|聊天记录|档案))')
_GIVEN = r'(?:(?:我)?(?:现在|刚刚?|刚才)?(?:给|发|贴|写|提供|说)(?:出|来|给你|的)*)'
_MATERIAL = r'(?:消息|信息|输入|材料|内容|文字|文本|描述|条件|数据|话|问题|情境|情况|图片|截图|为准)'
_ONLY = re.compile(
    r'(?<![不别非勿仅])(?<!不要)(?<!不用)(?:只|仅仅?|单单?|光)(?:允许|可以|能|许|需要|需|准|限于?|就)?'
    r'(?:根据|依据|基于|参考|考虑|使用|采用|依照|按照|围绕|看|用|按|读|靠|从|凭|以|就|听)'
    r'(?:我在?|我的|' + _GIVEN + r')?' + _CURRENT +
    r'(?:里|中|内|的)?(?:' + _GIVEN + r'|' + _MATERIAL + r'|(?=[，,。；;：:！!？?\s]|$))|'
    r'(?<!不)(?:范围|依据|来源|材料|信息|只|仅)(?:只|仅)?限(?:于)?' + _CURRENT)
_HISTORY = (r'(?:历史(?:消息|对话|聊天|记录)?|聊天记录|过往(?:记录|对话|聊天)|旧(?:消息|记录|对话|聊天|建议)|'
           r'(?:之前|以前|先前|过去|前面|上轮|上一轮|上次)(?:的|(?:聊|说|讲|提|谈)(?:过|到)?的?)?'
           r'(?:聊天|对话|消息|内容|信息|记录|建议|话|事情?|情况|经历)|'
           r'前文|上文|上下文|记忆)')
_PROFILE = r'(?:(?:个人|账号|账户|生辰)?档案|个人资料|账号资料|账户资料|已保存的?资料|(?:命|八字|星|生辰)?盘|生辰资料)'
_SOURCE = r'(?:任何|我的?|本人的?|账号中?的?|已保存的?|你(?:保存|记住)的?|过往的?)*(?:' + _HISTORY + '|' + _PROFILE + ')'
_SOURCES = _SOURCE + r'(?:(?:和|与|或|以及|、|跟|及)' + _SOURCE + r')*'
_NO_LOOKUP = (r'(?:禁止|不允许|不准|不许|不要|不用|无需|不得|不能|请勿|别|勿|不)(?:再|去|你|帮我|替我|主动)*'
              r'(?:查阅?|查询|查找|查看|调取|调用|读取|检索|访问|搜[索寻]?|翻[看阅查]?|回看|'
              r'参考|依赖|参照|结合|依据|根据|使用|利用|沿用|采纳|带入|用|看|读|套用|考虑|引入|加载)')
_DENIED = re.compile(_NO_LOOKUP + _SOURCES + '|' + _SOURCES + r'(?:都|一律|也|请|，|,)*' + _NO_LOOKUP)


def current_turn_only(question):
    """Restrict the entire turn only if both source classes are excluded."""
    request = questions._QUOTE.sub('，', re.sub(r'\s+', '', question))
    if _ONLY.search(request):
        return True
    denied = '，'.join(m[0] for m in _DENIED.finditer(request))
    return bool(re.search(_HISTORY, denied) and re.search(_PROFILE, denied))


# Only broad, neutral prompts may leave the private thread. Never interpolate
# the original utterance (or any model guess) into a home-screen greeting.
_FALL = re.compile(light_dialogue._EVENTS['fall'].pattern + r'|[摔跌绊滑]了?一?[跤次]|脚下[一打]滑|扭了?[下脚]|磕了?一下|崴了?脚')
_UNHURT = re.compile(
    r'没(?:有)?(?:受伤|摔伤|伤到|摔着)|一点事(?:也|都)?没|'
    r'(?:^|[，,。！!；;\s]|还好|幸好|好在|我|人|身体|但|不过)(?:倒是?|其实|真的)?没(?:有)?(?:什么|啥)?事'
    r'|(?:只是|只有|就是|只觉得)(?:有点|有些|挺|很|太)?(?:尴尬|丢人|丢脸|社死|不好意思)')
_SHOW = re.compile(r'音乐会|演唱会|演出|话剧|音乐剧|舞台剧|戏剧节|音乐节|独奏会|巡演|现场演奏')
_WISH = re.compile(r'想|希望|打算|计划|准备|要去|期待|买了|订了|约了|抢到|想听|想看')
_UNSAFE = re.compile(r'手术|医院|住院|骨折|出血|流血|急诊|就医|昏|撞头|严重|离世|生病|癌|怀孕|流产|自杀|家暴|'
                     r'已经好了|没事了|没去成|取消|不去了|不想|不打算|没摔|差点|险些|上个月|去年|以前|上周|前几天|[？?]')
_THIRD = re.compile(r'(?:朋友|同事|同学|家人|亲戚|闺蜜|室友|同桌|伴侣|对象|父母|妈妈?|爸爸?|哥哥?|姐姐?|弟弟?|妹妹?|'
                    r'爷爷|奶奶|女儿|儿子|小孩|孩子|别人|他|她|老板|同伴|男友|女友|老公|老婆|小[王李张陈])')
_WITNESS = re.compile(r'看[到见]|听[说到见]|目睹|撞见|碰见|遇到|遇见|发现|转述|有人|路人|行人|旁人|一位|那位|那个人|扶[了起]|新闻|视频')
_RECOVERY = re.compile(r'好些了|好一点|好点了|还疼|还痛|恢复得|缓过来|'
                       r'(?:腿|膝盖?|手|胳膊|脚踝?|腰|伤).{0,5}(?:疼|痛|伤|肿).{0,14}(?:怎么样|如何|好[点了些]|好一|还好|还[疼痛])')
_RECIPIENT = re.compile(r'(?:给|跟|和|对|向|回|回复|告诉|转告|问)(?:一下)?[他她]们?.{0,10}(?:发|回|说|讲|写|解释|消息|微信|短信|邮件|这事|那件事)|'
                        r'(?:发|写|回).{0,8}(?:给|跟)[他她]')
_DRAFT_REPLY = re.compile(r'[帮替代]我(?:给.{1,6})?回(?:复|信|消息|对方|[他她一条句]|.{1,6}一[句条])')
_REVISION = re.compile(r'(?:上一?|刚才的|[这那])[段句条份]|刚写的|再短|短一点|精简|缩短|改写|润色|换个说法|更委婉')
_CASUAL = re.compile(r'(?:我|今天|现在|有点|好|很|真|想|你|来|咱们|陪我|和我|跟我|随便|随意|一起)*'
                     r'(?:无聊|聊聊天?|聊点什么|说说话|不知道干什么|找点事做)(?:吧|呀|呢|啊|呗|嘛|[。！!？?~～])*')
_NEW = re.compile(r'另(?:一|外)|新(?:的|了|开|约|画|买|找|换)|又(?:有|约|画|接|来|去|换|不小心|摔|跌|滑|崴)|[另新]一场|下一[次轮场幅]|第二[次轮场幅]')
_STOP = re.compile(r'别|不要|不用|不想|不许|不必|不希望|忘掉|忘了|等我自己')
_CUT = re.compile(r'换[个一]?话题|聊点?别的|说点?别的|先不聊|另外一件|重新开始')
_MEMORY = re.compile(r'你(?:还)?记得|还记不记得|上次(?:聊|谈|说|提)|我(?:以前|之前|上次|昨天)(?:跟你|和你)?(?:说|提|聊)|回忆一下|翻[翻下]聊天记录')
_CONTINUE = re.compile(r'^(?:那|然后|后来|再|继续|接着|所以|还有|如果|可是|不过|但是|其实|对了?[，。]|嗯|没错|是的|不是|'
                       r'好[的吧呀啊。！]|有[的了]|还没|没[有去呢]|我[也还又就]|他说|她说|[它他她这]个|就[是按]|刚才(?:提|说|那|这|讲|聊)|前面|上[面轮])'
                       r'|(?:呢|怎么办|怎么回|展开|说具体点|举个例子)[呀啊吧。？?]*$')
# A shared date, speaker, or request for advice is weak evidence of a shared event.
_FILLER = re.compile(r'以后|今后|之后|往后|下次|下回|接下来|将来|稍后|到时候|'
                     r'了一|了个|了点|了一些|这次|那个|那场|一场|刚才|特意|今天|明天|昨天|晚上|早上|最近|之前|以前|上次|后来|现在|有点|一个|一下|这件事|那件事|'
                     r'自己|这个|那个|我的|你的|我们|你们|他们|她们|我想|还是|觉得|但是|如果|真的|一下|什么|'
                     r'怎么|怎样|如何|为什么|建议|分析|说说|看看|帮我|知道|记得|喜欢|打算|准备|想要|可以|好像')
_SPEAKER_VERB = re.compile(r'[我你他她][去来要想看听说问做]')
_TOPICS = [re.compile(pattern.pattern + '|' + extra) for (pattern, _, _), extra in zip(insight._TOPICS, (
    r'独自待|自己的时间', r'先听|听你说', r'画画|幅画|作画|画完|水彩画',
    r'和朋友见面|朋友聚餐', r'走走|散散步|河畔|遛弯|出去走', r'下班|出差|加班'))]


def _topics(text):
    return {i for i, pattern in enumerate([*_TOPICS, _FALL, _SHOW]) if pattern.search(text)}


def _terms(text):
    # Drop only standalone bigrams like 我去, keeping 去河边 and 河边 intact.
    return {w for w in db.grams(_FILLER.sub(' ', text)) if len(w) > 1 and not _SPEAKER_VERB.fullmatch(w)}


def related(first, second):
    return bool(_topics(first) & _topics(second) or _terms(first) & _terms(second))


_REFUSAL = re.compile(
    r'(?:别|不要|不许|不想|不用|不必|不希望你)(?:再|主动|总|老|一直|你|跟我|和我)*'
    r'(?:提(?!供)|追问|问起|翻旧账|记住|聊(?:这|那|以前|上次)|'
    r'问.{0,10}(?:事|了|后续)|(?:用|拿|说|保存|记).{0,8}(?:以前|之前|上次|记忆|偏好|印象|这件事))'
    r'|忘掉|忘了这|等我自己提')


def _split_refusal(text):
    """Separate a speaker's own veto from independent requests on either side."""
    if not (_STOP.search(text) or diet._NO_RECALL.search(text)):
        return '', text
    # Mask quotations before finding boundaries; offsets still index the
    # unmodified original. A later drafting task cannot cancel a prior veto.
    masked = questions._QUOTE.sub(lambda m: ' ' * len(m[0]), text)
    rejected, kept = [], []
    start = 0
    for part in re.finditer(r'[^，,。！？!?；;\n]+[，,。！？!?；;\n]*', masked):
        original = text[part.start():part.end()]
        scope = masked[start:part.end()].strip()
        if (not (_REFUSAL.search(part[0]) or diet._NO_RECALL.search(part[0])) or questions._OTHER.search(scope)
                or feng_shui.TRANSLATION.search(scope) or _DRAFT_REPLY.search(scope)
                or re.search(r'代写|翻成|改写|润色|帮我写|假设|台词|扮演|转述|(?:提醒|嘱咐|叮嘱|叫|让)我(?:以后)?别', scope)):
            kept.append(original)
        else:
            if kept and not _topics(original) and re.search(r'这件事|这事|刚[才刚]说', original):
                rejected.append(kept.pop())
            rejected.append(original)
        if part[0][-1] in '。！？!?；;\n':
            start = part.end()
    if not rejected:
        return '', text
    veto = ''.join(rejected)
    remaining = ''.join(part for part in kept if not callback(veto,part))
    return veto, remaining.strip()


def refuses(text):
    return bool(_split_refusal(text)[0])


def _other(text):
    subject = re.sub(r'^(?:今天|昨天|刚才|后来|上次|这次|是)?我?的?', '', text)
    return bool(questions._OTHER.search(text) or _THIRD.match(subject))


def mentioned(con, source):
    con.execute('INSERT OR IGNORE INTO memory_mentions(source) VALUES(?)', (source,))


def callback(source, reply):
    return related(source, reply) or bool(_FALL.search(source) and _RECOVERY.search(reply))


def lifetime(source):
    if _FALL.search(source):
        return 1
    if _topics(source) & {2, 4} and not _SHOW.search(source):
        return 3
    return 7


def available(con, account, note, *, since=None):
    """Probe just the proposed event, including pre-upgrade chat and home receipts."""
    source = note['source']
    prompt = note.get('greeting') or insight.greeting(note)
    # The source message anchors a correction too. Never greet with the old wording.
    rows = con.execute("""
        SELECT u.id,u.conversation AS thread,u.content AS text,u.created_at AS at,
               coalesce(r.content,'') AS reply,coalesce(a.answer_mode,'renli') AS mode,
               (s.source IS NOT NULL OR n.welcomed=1 OR n.text IS NULL AND n.user_message IS NOT NULL) AS seen
        FROM conversations c JOIN memory_messages u ON u.conversation=c.id AND u.role='user'
        JOIN messages completed ON completed.conversation=u.conversation AND completed.client_id=u.client_id AND completed.role='assistant'
        LEFT JOIN memory_messages r ON r.id=completed.id
        LEFT JOIN answer_modes a ON a.answer=r.id
        LEFT JOIN impression_notes n ON n.user_message=u.id
        LEFT JOIN memory_mentions s ON s.source=u.id
        WHERE c.account=? ORDER BY u.rowid""", (account,))
    # Derive old mentions from surviving completed turns. The first reply to
    # a disclosure and a user's own follow-up do not spend the one callback.
    seen = veto = found = known = False
    previous = {}
    translating = set()
    for row in rows:
        text, thread = row['text'], row['thread']
        if feng_shui.STOP_TRANSLATION.search(text):
            translating.discard(thread)
            text = feng_shui.active_request(text)
        elif advisory_routing.ongoing_translation(text, [text]):
            translating.add(thread)
        if thread in translating:
            continue
        own = row['id'] == note['id']
        if found and not light_dialogue.writing_task(text) and not questions._QUOTE.search(text) and re.search(
                r'你记错|不是我|不去看了|已经好了|已经没事|取消了', text):
            return False
        # A refusal governs the user's own event even when the actual task
        # that follows it was a professional reading rather than a chat.
        rejected, _ = _split_refusal(text)
        if ((not since or row['at'] >= since) and rejected
                and not re.search(r'^(?:请|你|就)?(?:这次|这轮|这回|这一次)(?!.*以后)', rejected)):
            if not _topics(rejected) or related(source, rejected):
                veto = True
        if row['mode'] != 'renli' or not own and (_other(text) or _WITNESS.search(text)
                                                 or questions._TASK.search(text) or _DRAFT_REPLY.search(text)):
            continue
        if (found and previous.get(thread) and _FALL.search(source)
                and _UNHURT.search(questions._QUOTE.sub('',text))):
            return False
        matches = own or related(source, text)
        if matches and _NEW.search(text):
            if found and not own:
                return False
            seen = False
        if matches:
            known = True
            seen |= bool(row['seen'])
            found |= own
        elif known and not (previous.get(thread) and _CONTINUE.search(text)) and not _MEMORY.search(text):
            if callback(source, row['reply']) or prompt in row['reply']:
                seen = True
        previous[thread] = matches
    return found and not (seen or veto)


def candidate(history, day):
    """Use completed, first-person conversational turns only. Never issue a question."""
    for index, _, text in reversed(list(questions._chat(history))):
        row = history[index]
        if not row['day']:
            continue
        days = (date.fromisoformat(day) - date.fromisoformat(row['day'])).days
        if days > 7:
            break
        if (len(text) > 100 or _UNSAFE.search(text) or _THIRD.search(text) or _WITNESS.search(text)
                or questions._TASK.search(text) or questions._QUOTE.search(text)
                or light_dialogue.writing_task(text) or _DRAFT_REPLY.search(text) or refuses(text)):
            continue
        if _FALL.search(text) and re.search(r'我|刚|今天|昨天|不小心|路上|下楼|出门|^摔', text):
            if _UNHURT.search(text):
                return None
            prompt = '今天好些了吗？'
        elif _WISH.search(text) and _SHOW.search(text) and re.search(r'我|^想|^打算|^准备', text):
            prompt = '你惦记的那场演出，有新消息了吗？'
        elif _WISH.search(text) and re.search(r'我|^想|^打算|^准备', text) and _topics(text) & {2,4}:
            prompt = '今天还想画一会儿吗？' if 2 in _topics(text) else '后来有空出去走走吗？'
        else:
            continue
        if 1 <= days <= lifetime(text):
            return dict(id=row['id'], source=text, greeting=prompt)
        break


# Match a film choice without broadening recall for unrelated events.
_FILM_TASK = re.compile(
    r'(?:推荐|挑|选|看(?:什么|哪部|啥))[^，。！？?]{0,10}(?:电影|影片|片单|部片子?)(?=给我|好|吧|吗|呢|看看|[，,。！？!?；;\s]|$)'
    r'|(?:电影|影片|选片|片单).{0,10}?(?:推荐|挑|选)(?:给我)?(?:[一二两几三四五\d]部|一下|吗|呢|吧|[。！？!?]|$)')
_GENRE = r'(?:(?:恐怖|惊悚|悬疑|动作|爱情|科幻|喜剧|剧情|战争|动画|纪录|犯罪|冒险|奇幻|家庭|文艺)(?:片|电影)|喜剧|悲剧)'
_FILM_PREFERENCE = re.compile(
    r'我(?:最近|今晚|今天|这次|平时|一直|现在|已经|其实|一向|最|很|更|比较|特别)*'
    r'(?=不|从不|只|喜欢|爱|偏爱|讨厌|想)(?:不太?|从不|不再|只)?(?:喜欢|爱|偏爱|讨厌|想)?看(?:轻松|搞笑|温暖|治愈)?的?' + _GENRE + r'了?'
    r'(?:[，,](?:也|还)?(?:不|只|别|不要|也不)(?:想|爱)?看' + _GENRE + r')?')
_FILM_REVOKE = re.compile(r'删除|删掉|忘掉|清除|记错|不是我|我没(?:有)?说|作废|(?:别|不要|不用|不许)(?:再)?(?:存|保存|记|用|参考|按)')
_FILM_MENTION = re.compile(r'观影|电影|看片|片单|' + _GENRE)


def _film_source(con, account, hidden, since):
    # Stream completed user turns, including standing translation instructions.
    rows = con.execute('''
        SELECT u.id,u.conversation,u.content,a.answer_mode,u.created_at
        FROM conversations c JOIN memory_messages u ON u.conversation=c.id AND u.role='user'
        JOIN memory_messages r ON r.conversation=c.id AND r.client_id=u.client_id AND r.role='assistant'
        JOIN answer_modes a ON a.answer=r.id
        WHERE c.account=? AND NOT EXISTS(SELECT 1 FROM chat_images i WHERE i.user_message=u.id)
        ORDER BY u.rowid''', (account,))
    latest = None
    last_thread = None
    speakers = defaultdict(advisory_routing.SpeakerState)
    for uid, thread, text, mode, created in rows:
        from_owner = speakers[thread].observe(text)
        follows = last_thread == thread
        if follows:
            last_thread = None
        if mode != 'renli' or not from_owner:
            continue
        if follows and re.fullmatch(r'(?:请|帮我)?(?:删除|删掉|忘掉|清除)(?:上|这)一?条(?:记忆|偏好)?[吧。！!]*', text):
            latest = None
        if not _FILM_MENTION.search(text):
            continue
        if feng_shui.TRANSLATION.search(text) or light_dialogue.writing_task(text):
            continue
        if re.search(r'(?:这次|本次|本轮|这回).{0,5}(?:不用|别|不要)', text):
            continue
        if _FILM_REVOKE.search(questions._QUOTE.sub('', text)) and not _other(text):
            latest = None
            continue
        if _other(text) or questions._TASK.search(text) or questions._QUOTE.search(text) or questions._QUESTION.search(text):
            continue
        for match in _FILM_PREFERENCE.finditer(text):
            if match.start() and text[match.start()-1] not in '，,。；;！!\n ':
                continue
            if match.end() < len(text) and text[match.end()] not in '，,。；;！!\n ':
                continue
            if created < since and re.search(r'最近|今晚|今天|这次|想看', match[0]):
                continue
            latest = None if uid in hidden or refuses(text) else (uid, match[0])
            last_thread = thread if latest else None
    return latest


# After removing a preference, do not leave its pronoun or an implied
# object behind. A new sentence or an independent clause ends the link.
_FOOD_TAIL = re.compile(r'(?<!其)它|[这那](?:个|种|样)(?:味|馅|食材|东西)|'
                        rf'(?:{diet._HABIT}|也|总会|还会)(?:不[点选买加放要]|避开|挑出来|这样)[了的啊呢]*[，,。！？!?；;\n]*$')


def _independent_facts(text, medical_recall):
    omitted = set(diet.order_terms(text))
    kept = []
    dependent = False
    for part in re.split(r'(?<=[，,。！？!?；;\n])', text):
        if diet._MEDICINE.search(part):
            dependent = False
            if not medical_recall:
                continue
        elif diet.dietary_turn(part) or dependent and _FOOD_TAIL.search(part):
            dependent = part.endswith(('，', ','))
            continue
        dependent = False
        if part.strip(' ，,。！？!?；;\n') not in omitted and not diet.suppress_history(part):
            kept.append(part)
    return ''.join(kept).strip().rstrip('，,')


# A durable opt-out names a field or a specific prior turn. Topic overlap
# alone (e.g. two different addresses) is not authority to withdraw either.
_ERASE = re.compile(r'删[除掉去]?|清[空除掉]|移除|抹[掉去了]|忘[掉记了]|'
                    r'(?:别|不要|不用|不再|不许|停止)(?:再|继续)?(?:保存|保留|记录|记(?!得|错|成)[住下着]?|存[储着]?)')
_COLLECTIVE = re.compile(rf'(?:新旧|两[个条项]|全部)?都?(?:{_ERASE.pattern})了?[。！!]*')
_POINTER = re.compile(r'(?:上|前|这|那)一?[条件句项个]|刚[才刚](?:说|提)的?')
_HANDLE = re.compile(r'(论坛|社区|游戏|平台|微信|微博|群)(?:里|上)?(?:的|那个|这个|以前的)*(?:网名|昵称|用户名|马甲名?|(?=叫))')
_COMMUTE = re.compile(r'通勤|[上下]班.{0,8}(?:坐|乘|骑|步行|开车)|(?:坐|乘|骑|步行|开车).{0,8}[上下]班')


def _withdrawal(part):
    plain = questions._QUOTE.sub('', part)
    verb = _ERASE.search(plain)
    if (not verb or diet._KEEP.search(plain) or re.search(r'不删|不忘|不清除|我(?:又|都|自己)?忘|别忘|怎么删|如何删|'
            r'简历|草稿|文件|文案|短信|邮件|照片|[吗么]$', plain)
            or diet._ONE_TURN.search(plain) and not re.search(r'删|清除|忘掉', plain)):
        return None
    if verb[0] in ('忘记','忘了') and not re.search(r'^忘记|请|把|将|麻烦|帮我|吧$', plain):
        return None
    target = _ERASE.sub('', part, count=1)
    target = re.sub(r'^(?:请|你|麻烦|帮我|把|将|从记忆里|关于|以后|之前|以前|我的?|记的|记录的|存的|说过的|那个|这个)+', '', target)
    target = re.sub(r'(?:的|[这那]一?[条件](?:事)?|长期记忆|记忆|记录|偏好|全|都|了|吧)+$', '', target)
    target = target.strip('“”"《》‘’ ')
    if (not target and (_POINTER.search(plain) or '从记忆里' in plain or verb[0].startswith(('别', '不要', '不用', '停止')))) or _POINTER.fullmatch(target):
        return ''
    return target if len(target) >= 2 else None


def _names(target, part):
    if target in ('通勤', '通勤方式'):
        return not _other(part) and _COMMUTE.search(part)
    if handle := _HANDLE.search(target):
        saved = _HANDLE.search(part)
        return saved and saved[1] == handle[1] and _other(target) == _other(part)
    if target not in part:
        return False
    return _other(target) == _other(part)


def _withdrawals(con, account):
    # Look for instructions independently of top-k retrieval. Replay speaker
    # ownership only in threads containing a possible instruction.
    threads = con.execute("""SELECT m.conversation,m.content FROM memory_messages m JOIN conversations c ON c.id=m.conversation
        WHERE c.account=? AND m.role='user' AND m.content GLOB '*[删清移抹忘记存留]*'""", (account,))
    cutoffs, changed = {}, {}
    for thread in {t for t, text in threads if _ERASE.search(text)}:
        speaker = advisory_routing.SpeakerState()
        previous = None
        for seq, uid, text, at in con.execute("""SELECT rowid,id,content,created_at FROM memory_messages
                WHERE conversation=? AND role='user' ORDER BY rowid""", (thread,)):
            owner = speaker.observe(text)
            plain = questions._QUOTE.sub('', text)
            if (owner and _ERASE.search(plain) and not (diet._INDIRECT.search(plain) or diet._NONFACT.search(plain)
                    or _DRAFT_REPLY.search(plain) or feng_shui.TRANSLATION.search(plain)
                    or re.search(_THIRD.pattern + r"(?:说|让我|要求|希望|问)", plain))):
                kept = []
                for part in re.split(r'(?<=[，,。！？!?；;\n])', text):
                    target = _withdrawal(part.rstrip('，,。！？!?；;\n'))
                    if uid in changed and _COLLECTIVE.fullmatch(part):
                        continue
                    if target is None:
                        kept.append(part)
                        continue
                    if target == '' and kept and (field := _HANDLE.search(kept[-1])):
                        target = field[0]
                        kept.pop()
                    if target:
                        cutoffs[target] = max(cutoffs.get(target, (0, '')), (seq, at))
                    elif kept and not re.search(r'上一?[条句]', part):
                        kept.pop()
                    elif previous:
                        changed[previous] = ''
                    changed[uid] = ''
                if uid in changed:
                    changed[uid] = ''.join(kept).strip('，,')
            previous = uid if owner else None
    return changed, cutoffs


def _project_withdrawals(rows, changed, cutoffs, clean):
    # Match whole clauses before excerpt clipping. An assistant reply can
    # contain only the withdrawn value, without naming the field.
    affected = set()
    echoes = {}
    projected = []
    for row in rows:
        key = row['conversation'], row['client_id']
        text = changed.get(row['id'], clean(row))
        targets = [term for term, (until, _) in cutoffs.items() if row['seq'] <= until]
        if row['role'] == 'assistant':
            if key in affected or any(_names(t, text) for t in targets):
                continue
            if not any(value in text and row['seq'] <= until for value, until in echoes.items()):
                projected.append(row)
            continue
        parts = re.split(r'(?<=[，,。！？!?；;\n])', text)
        kept = []
        for part in parts:
            term = next((t for t in targets if _names(t, part)), None)
            if not term:
                kept.append(part)
                continue
            field = _HANDLE.search(part) if _HANDLE.search(term) else None
            rest = part[field.end():] if field else part.partition(term)[2]
            if value := re.match(r'(?:叫|是|为)([\w-]{2,24})', rest):
                echoes[value[1]] = cutoffs[term][0]
        if row['id'] in changed or len(kept) != len(parts):
            affected.add(key)
            if value := ''.join(kept).strip('，,'):
                projected.append(dict(row, content=value))
        else:
            projected.append(row)
    return projected


def _confirmed_diet(con, account, note, withdrawn_fields):
    # A lifestyle question can receive a confirmed note without running
    # meal retrieval. Reuse the same item-level corrections on this path.
    memory = diet.DietaryMemory('', True, withdrawn_fields=withdrawn_fields)
    original = None
    for seq, uid, thread, text in con.execute("""SELECT m.rowid,m.id,m.conversation,m.content FROM memory_messages m
            JOIN conversations c ON c.id=m.conversation WHERE c.account=? AND m.role='user'
            ORDER BY m.rowid""", (account,)):
        if uid == note['id']:
            if not memory.observe(thread, note['source']):
                return None
            original = memory._facts.copy()
            if not original:
                return note
            memory._drop({key for key in original if seq <= withdrawn_fields.get(key, -1)})
        elif original:
            memory.observe(thread, text, sequence=seq)
        else:
            memory.speakers.setdefault(thread, advisory_routing.SpeakerState()).observe(text)
    if not original:
        return note
    kept = [v for k, v in original.items() if memory._facts.get(k) == v]
    if len(kept) == len(original):
        return note
    if kept:
        return dict(note, source='，'.join(kept), text='，'.join(kept))
    return None


class Recall:
    """One App turn. Expanded search terms can find evidence but never grant permission."""
    def __init__(self, con, account, thread, question, now, zone, *, translating=False, withdrawn_fields=None):
        import impressions
        self.thread = thread
        self.question = question
        self.offset = int(now.astimezone(zone).utcoffset().total_seconds() / 60) if zone else 480
        self.today = (now + timedelta(minutes=self.offset)).date()
        self.since = (now - timedelta(hours=6)).isoformat(timespec='seconds')
        self.translating = translating
        self.offer = None
        self.rejected, self.request = _split_refusal(question)
        self.veto = not translating and bool(self.rejected or impressions.declines_preferences(question))
        self.ordinary = not translating and not (questions._QUOTE.search(question) or _RECIPIENT.search(question)
                      or _DRAFT_REPLY.search(question) or
                      re.search(r'帮我写|代写|改写|台词|翻译|翻成|润色|扮演', question))
        self.other = _other(question)
        self.fresh = bool(_NEW.search(question))
        self.recall = self.ordinary and bool(_MEMORY.search(question))
        self.casual = self.ordinary and bool(_CASUAL.fullmatch(question))
        self.reset = self.casual or advisory_routing.GREETING.fullmatch(question) or _CUT.search(question)
        self.diet = None
        # The owner of durable revocations can supply {fact_key: last_message_rowid}.
        self.withdrawn_fields = withdrawn_fields or {}
        self.dietary_preferences = []
        self.needs_meal_intent = False
        self.candidate_menu = False
        self.clear_diet = not translating and diet.clears_diet(question)
        if not translating and diet.meal_request(question):
            planning = re.search(r'帮我写.{0,5}(?:清单|菜谱|食谱|菜单)', question)
            # Using a preference and mentioning it are independent permissions.
            answer_task = diet.response_request(question)
            separate = answer_task != question and (not self.rejected or diet._SILENT.search(self.rejected)
                                                    or diet._REVOKE.search(self.rejected))
            allowed = (self.ordinary or planning) and (not self.veto or separate)
            self.diet = diet.DietaryMemory(answer_task, bool(allowed), withdrawn_fields=self.withdrawn_fields)
        self.withdrawn, self.cutoffs = _withdrawals(con, account)
        self.hidden = set()
        self.edits = {}
        self.medical_recall = bool(diet._MEDICINE.search(question))
        self.used = {}
        for row in con.execute("""SELECT user_message,text,edited_at,welcomed,confirmed,source
                                  FROM impression_notes WHERE account=?""", (account,)):
            if not row['text'] or row['edited_at'] or row['confirmed'] and not insight.is_generated(row['text']):
                self.hidden.add(row['user_message'])
                if self.diet and row['confirmed'] and row['text']:
                    self.edits[row['user_message']] = row['text']
            if row['welcomed'] and row['text']:
                self.used[row['user_message']] = row['text'] if row['edited_at'] else row['source']
        self.used.update((row[0],row[1]) for row in con.execute("""
            SELECT s.source,m.content FROM memory_mentions s JOIN memory_messages m ON s.source=m.id
            JOIN conversations c ON m.conversation=c.id WHERE c.account=?""", (account,)))
        self.film_task = not self.diet and bool(_FILM_TASK.search(question))
        self.film_source = None
        if (self.film_task and self.ordinary and not (self.veto or self.other or _THIRD.search(question))
                and not (_FILM_REVOKE.search(question) or re.search(
                    r'别|不要|不用|不按|不参考|[替给为帮](?!我|自己)|[和跟]我|客户|客人|票价|影评|写|分析|翻译|解释|如何|怎么', question))
                and not _FILM_PREFERENCE.search(question)):
            self.film_source = _film_source(con, account, self.hidden.union(self.withdrawn), self.since)

        if self.casual and not self.veto:
            proposed = candidate(impressions._history(con, account, self.offset), self.today.isoformat())
            if (proposed and proposed['id'] not in self.hidden and proposed['id'] not in self.withdrawn
                    and impressions.may_ask(con, account, proposed)):
                self.offer = proposed

    def meal_context(self, rows, clean):
        # Only recent requests can fill in an omitted task, never an
        # assistant suggestion or terms added by the search model.
        if self.diet or not self.ordinary or self.veto or self.reset or self.film_task:
            return self.diet
        recent = []
        for row in reversed(rows):
            if row['conversation'] != self.thread or row['role'] != 'user':
                continue
            if row['created_at'] < self.since or row['id'] in self.hidden or row['photo']:
                break
            text = clean(row)
            if _CUT.search(text) or diet.suppress_history(text):
                break
            recent.append(text)
            if len(recent) == 6:
                break
        if recent and diet.meal_followup(self.question, recent[::-1]):
            self.diet = diet.DietaryMemory(self.question, True, withdrawn_fields=self.withdrawn_fields)
        elif diet.possible_meal(self.question):
            # An implicit choice needs both a food topic and a positive
            # reading of the user's intent from the router.
            self.diet = diet.DietaryMemory(self.question, True, withdrawn_fields=self.withdrawn_fields)
            self.needs_meal_intent = True
        elif diet.candidate_choice(self.question, recent[0] if recent else ""):
            self.diet = diet.DietaryMemory(self.question, True, withdrawn_fields=self.withdrawn_fields)
            self.candidate_menu = True
        return self.diet

    def meal_topic(self):
        """Choosing food and using a personal preference are different decisions."""
        return bool(self.diet or diet._PREFERENCE.search(self.question)
                    or any(diet._food_topic(part) for part in re.split(r'[，,。；;！？!?\n]', self.question)))

    def meal_preferences(self, chart_subject, purpose=None):
        # A model resolves an implicit diner. It cannot move an explicitly
        # first-person meal to a different diner, or undo a local veto.
        if purpose == 'skip' or self.needs_meal_intent and purpose not in ('self', 'recall'):
            return []
        if purpose == 'other' and not (self.diet and self.diet.diner == 'self'
                                      and not self.other and diet.meal_request(self.question)):
            return []
        if self.candidate_menu and purpose != 'self':
            return []
        # A routing hint about somebody else's chart may describe the
        # background. Only override it with an explicit first-person diner.
        if not self.diet or (chart_subject == 'other' and self.diet.diner != 'self'):
            return []
        return self.dietary_preferences

    def scan_diet(self, rows, clean):
        # Consume owner statements before lexical top-k truncation. Expanded
        # queries reuse the completed projection for this turn.
        if not self.diet.allowed or self.diet.done:
            return
        prior_diner = None
        prior_text = ''
        remaining = 0
        for row in rows:
            if row['role'] != 'user':
                continue
            text = self.edits.get(row['id'], '') if row['id'] in self.hidden or row['photo'] else clean(row)
            thread = row['conversation']
            if not self.diet.observe(thread, text, sequence=row['seq']):
                if row['conversation'] == self.thread:
                    prior_diner, prior_text = None, ''
                continue
            current = row['conversation'] == self.thread and row['created_at'] >= self.since
            if current:
                prior_text = '' if _CUT.search(text) or diet.suppress_history(text) else text
            if current and not self.diet.diner:
                # An acknowledgement or a list of ingredients does not change
                # the diner. Keep the same scope as the six-turn local window.
                remaining -= 1
                if _CUT.search(text) or remaining <= 0:
                    prior_diner = None
                if diet._MEAL_CONTEXT.search(text) and (who := diet.diner(text)):
                    prior_diner, remaining = who, 6
        if _CUT.search(self.question):
            prior_diner = None
            prior_text = ''
        # storage.memory excludes the pending user turn. Apply it once, using
        # the same speaker, corrections and fact keys as the archived turns.
        if not self.diet.observe(self.thread, self.question) or prior_diner == 'other':
            self.diet.allowed = False
        elif not self.candidate_menu or diet.menu_matches(self.question, self.diet.active):
            self.dietary_preferences = self.diet.preferences(prior_text)
        self.diet.done = True

    def select(self, rows, expanded, clean):
        if self.withdrawn:
            rows = _project_withdrawals(rows, self.withdrawn, self.cutoffs, clean)
        if self.translating:
            rows = [r for r in rows if r['conversation'] == self.thread]
            if not any(r['role'] == 'user' and diet.suppress_history(clean(r)) for r in rows):
                return rows
        if self.veto and not (self.rejected and _REVISION.search(self.request)):
            return []
        # Keep user and answer together, never granting recall on the strength
        # of a previous assistant's speculation. Clip only after this check.
        turns = {}
        for row in rows:
            turns.setdefault((row['conversation'], row['client_id']), []).append(row)
        local = [key for key in turns if key[0] == self.thread]
        for i in range(len(local)-1, -1, -1):
            if any(r['role']=='user' and _CUT.search(clean(r)) for r in turns[local[i]]):
                local = local[i:]
                break
        active = set(local[-6:]) if not self.reset else set()
        follow = _CONTINUE.search(self.question) or advisory_routing.continues_topic(self.question)
        allowed = set()
        projected = {}
        # A control message can itself quote the old preference. Suppress
        # its paired answer and any previous echo before local continuity.
        # A portion of food (他那份) is not a request to edit earlier text.
        # Drafting a new message is not an edit of the whole conversation.
        # Only a request targeting the last exchange may keep that original.
        editing = (_REVISION.search(re.sub(r'[这那]份', '', self.question))
                   or re.search(r'改成.{0,6}(?:语|文)|刚才.{0,5}说的|原文|原话', self.question))
        edit_target = local[-1] if editing and local else None
        controls = {r['id'] for r in rows if r['role'] == 'user' and diet.suppress_history(clean(r))}
        revoked = {r['conversation']: r['id'] for r in rows if r['id'] in controls}
        before_control = set(revoked)
        orders = diet.current_order((r for k in local[-6:] if k in active for r in turns[k]
                                     if r['created_at'] >= self.since and r['id'] not in self.hidden),
                                    clean, controls, self.question, self.diet)
        for key, pair in turns.items():
            if key[0] in before_control and any(r['id'] == revoked[key[0]] for r in pair):
                before_control.remove(key[0])
            # Declining a callback does not abandon an unrelated draft. A
            # simultaneous edit can only use the latest local exchange.
            if self.veto and (not local or key != local[-1] or key not in active):
                continue
            user = next((r for r in pair if r['role'] == 'user'), None)
            if self.film_task:
                if user and self.film_source and user['id'] == self.film_source[0]:
                    projected[user['id']] = dict(user, content=self.film_source[1])
                    for row in pair:
                        if row['role'] == 'assistant':
                            projected[row['id']] = None
                    allowed.add(key)
                    continue
                if any(_FILM_MENTION.search(clean(r)) for r in pair):
                    # Keep local requests and discussions, but never revive an old
                    # preference or a recommendation echoing one from another turn.
                    if key not in active or not user or _FILM_PREFERENCE.search(clean(user)):
                        continue
                    for row in pair:
                        if row['role'] == 'assistant' and re.search(_GENRE, clean(row)):
                            projected[row['id']] = None
            if not user:
                if key in active and not self.veto:
                    allowed.add(key)
                continue
            if user['id'] in self.hidden:
                continue
            if self.offer and self.offer['id'] == user['id']:
                continue
            rejected, text = _split_refusal(clean(user))
            if rejected:
                if key in active and not self.recall and not related(self.question, rejected):
                    for prior in active & allowed:
                        if not _topics(rejected) or any(callback(rejected, clean(r)) for r in turns[prior]):
                            allowed.discard(prior)
                if not text:
                    continue
                # Change only the model's view. A replay must keep the user's
                # original wording, and an old check-in must not leak back in.
                projected[user['id']] = dict(user, content=text)
                for row in pair:
                    if row['role'] == 'assistant' and callback(rejected, clean(row)):
                        projected[row['id']] = None
            recent = user['created_at'] >= self.since and user['id'] not in self.used
            if self.diet or self.clear_diet or controls:
                for row in pair:
                    if row['role'] == 'assistant' and diet.dietary_turn(clean(row)):
                        projected[row['id']] = None
            # Current drafts may quote an ingredient. Do not expose a stable
            # food preference to an unrelated task just because it is recent.
            food = diet.dietary_turn(text)
            order = orders.get(user['id'], [])
            if (order or user['id'] in controls or food and key != edit_target
                    or (food or diet._MEDICINE.search(text)) and (self.diet or self.clear_diet or controls or key not in active)):
                if self.diet or order:
                    limits = []
                    if (self.diet and self.diet.allowed and key in active and recent
                            and key[0] not in before_control and user['id'] not in controls):
                        limits = [diet.current_limit(text)]
                    selected = [item for item in order + limits if item]
                    text = text if order and '，'.join(order) == text.rstrip('。') else '，'.join(selected)
                else:
                    text = _independent_facts(text, self.medical_recall)
                if not text:
                    continue
                projected[user['id']] = dict(user, content=text)
                # An assistant can echo omitted facts without using a preference verb.
                for row in pair:
                    if row['role'] == 'assistant':
                        projected[row['id']] = None
            if self.veto:
                if (recent and (light_dialogue.writing_task(text) or _DRAFT_REPLY.search(text)
                                or related(self.request,text))
                        and not callback(self.rejected,text)
                        and not any(callback(self.rejected,clean(r)) for r in pair if r['role']=='assistant')):
                    allowed.add(key)
                continue
            # An earlier assistant question can reintroduce an event even if the
            # original message was in another thread and no preference is sent.
            if (key in active and self.ordinary and not (follow or self.recall)
                    and any(not related(self.question, source) and
                            any(callback(source, clean(r)) for r in pair)
                            for source in self.used.values())):
                continue
            # A person mentioned in a current task (or a new price/item)
            # is not a thread switch. Apply subject matching only to recall.
            if key in active and (recent or follow or not self.ordinary):
                allowed.add(key)
                continue
            if self.diet:
                continue  # Only the projected constraints may leave their source thread.
            if self.reset or self.fresh or not self.ordinary or _other(text) != self.other:
                continue
            if ((self.recall and not _topics(self.question)) or related(self.question, text)
                    or expanded != self.question and related(expanded, text)):
                allowed.add(key)
        return [projected.get(r['id'],r) for r in rows
                if ((r['conversation'],r['client_id']) in allowed or self.offer and r['id'] == self.offer['id'])
                and projected.get(r['id'],r) is not None]

    def preferences(self, con, account, state):
        if self.veto or self.other:
            return {'answers':[]}
        import storage
        state = storage.memory_preferences(con, account, state)
        if self.cutoffs and state.get('answers'):
            dates = dict(con.execute("SELECT question_id,answered_at FROM impression_questions WHERE account=?", (account,)))
            state['answers'] = [a for a in state['answers'] if not any(
                (dates.get(a['id']) or '') <= at and _names(term, a['text'] + a['answer'])
                for term, (_, at) in self.cutoffs.items())]
        if note := state.get('impression'):
            if note.get('id') in self.withdrawn:
                state.pop('impression')
            elif diet.dietary_turn(note['source']):
                if not self.diet:
                    state['impression'] = _confirmed_diet(con, account, note, self.withdrawn_fields)
            elif any((note.get('source_at') or '') <= at and (_names(term, note['source']) or _names(term, note['text']))
                     for term, (_, at) in self.cutoffs.items()):
                state.pop('impression')
        if self.film_task and state.get('impression') and _FILM_MENTION.search(state['impression']['source']):
            state.pop('impression')
        if note := state.get('impression'):
            source = note['source']
            if self.clear_diet and diet.dietary_turn(source):
                state.pop("impression")
                return state
            if self.diet:
                # Explicitly confirmed edits may be quoted on request, but
                # only the clauses that survived later corrections and vetoes.
                edited = [clause for clause in self.dietary_preferences if clause in source]
                if self.diet.usage == 'recall' and edited and note.get('source_kind') == 'user_edit':
                    state['impression'] = dict(note, text='，'.join(edited), source='，'.join(edited))
                else:
                    state.pop('impression')
                return state
            requested = not self.fresh and (self.recall or related(self.question, source))
            if requested:
                return state
            # A confirmed event reaches the writer independently of archive
            # retrieval. Apply the same history, expiry and opt-out checks here.
            stale = False
            if note['source_at'] and (_topics(source) or _WISH.search(source)):
                when = datetime.fromisoformat(note['source_at']) + timedelta(minutes=self.offset)
                stale = (self.today - when.date()).days > lifetime(source)
            if (self.reset or self.fresh or stale or note['id'] in self.used or
                    not available(con, account, note)):
                state.pop('impression')
            elif self.ordinary:
                self.offer = note
        return state

    def completed(self, con, answer):
        if self.offer and callback(self.offer['source'], answer):
            mentioned(con, self.offer['id'])
