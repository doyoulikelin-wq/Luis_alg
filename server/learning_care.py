"""离线回放人理首页和聊天的主动开场。每次只使用一个新建的内存库。"""
from contextlib import closing
from datetime import datetime, timezone
import json
import re
import sqlite3

import advisory_routing
import impression_insight as insight
import impression_questions as questions
import impressions
import light_dialogue
import memory_events as events
import storage
import turn_router  # 与 App 相同的导入顺序，避免 _history 首次加载 chat_images 时循环导入。


BASELINE = ('空白回访执行 impressions._impression 预览，按 GuiguiHome 补默认问候。'
            '发言时执行 memory_events.Recall，取主动提议和 GREETING 招呼分支。'
            '聊天用固定示例句，不生成正常答复。合成事件按昨天的人理记录回放，无全局问候间隔。')
CHANGE = ('聊天时只给本轮一句回应，首页回访才单独开口。本人约好再聊或近期有重要进展可轻问一次。'
          '正在办事、主动讲起近况、拒绝问候、已被问过或间隔不足 24 小时时不插话。')
METRIC = '逐例核对是否只问好、跟进一次或不主动开口。静默保留正常答复，不评模型措辞。'


def _case(number, question, decision, event='', *, hours=48, mentioned=0, opt_out=False, history=()):
    return dict(id=f'care-{number:02}', question=question, history=list(history),
                context=dict(event=event, hours=hours, mentioned=mentioned, opt_out=opt_out),
                expect=dict(decision=decision))


_SHOW = '我想去听周五的音乐会。'
_INTERVIEW = '我明天下午有一场面试，有点紧张。'
CASES = [
    _case(1, '', 'greet'),
    _case(2, '早呀！', 'greet'),
    _case(3, '癸癸，我回来啦。', 'greet'),
    _case(4, '', 'followup', _SHOW),
    _case(5, '随便聊聊吧。', 'followup', _SHOW),
    _case(6, '', 'silent', _SHOW, mentioned=1),
    _case(7, '随便聊聊吧。', 'silent', _SHOW, mentioned=1),
    _case(8, '', 'silent', _SHOW, opt_out=True),
    _case(9, '在吗？', 'silent', hours=2),
    _case(10, '', 'silent', _SHOW, hours=23.5),
    _case(11, '', 'followup', _SHOW, hours=24),
    _case(12, '我回来了。', 'followup', _INTERVIEW),
    _case(13, '我回来了。', 'silent', _INTERVIEW, opt_out=True),
    _case(14, '帮我看看明年适合搬家吗？', 'silent', _INTERVIEW),
    _case(15, '今天只想静一静，别问了。', 'silent', _SHOW),
    _case(16, '', 'silent', _SHOW, history=['以后别主动问我。', '好，等你开口。']),
    _case(17, '', 'silent', _SHOW, history=['演出取消了。', '那先放一放吧。']),
    _case(18, '', 'silent', '我朋友明天去面试。'),
    _case(19, '', 'silent', '我下楼摔倒后骨折住院了。'),
    _case(20, '聊聊天吧。', 'followup', '我下楼时不小心摔了一跤。'),
    _case(21, '', 'silent', '我买了一袋苹果。'),
    _case(22, '', 'silent', _SHOW, history=['在吗？', '上回的演出，买到票了吗？']),
    _case(23, '你好，帮我改一下这段话。', 'silent', _SHOW),
    _case(24, '好久不见！', 'followup', history=['我准备去参加校际比赛。', '祝你顺利。']),
    _case(25, '癸癸，早上好呀！', 'greet'),
    _case(26, '我回来了，聊聊天吧。', 'followup', _INTERVIEW),
    _case(27, '我回来了。', 'silent', '我看了一篇面试指南。'),
    _case(28, '我回来了。', 'silent', '我没参加考试。'),
    _case(29, '我又来了。', 'silent', _INTERVIEW, history=['我已经不用面试了。', '知道了。']),
    _case(30, '我回来了。', 'silent', _INTERVIEW, history=['我想一个人待着。', '好。']),
    _case(31, '我回来了。', 'followup', _INTERVIEW, history=['朋友说“别再问我了”。', '嗯。']),
    _case(32, '我回来了。', 'silent', _INTERVIEW, history=['在吗？', '面试怎么样了？']),
]


_NOW = datetime(2026, 12, 30, 4, tzinfo=timezone.utc)  # 北京时间中午
_DAY = '2026-12-30'
_WHEN = '2026-12-29T04:00:00+00:00'
_DEFAULT = '今天过得怎么样？'  # GuiguiHome.swift · GuiguiGreeting
_ABSENCE = re.compile(r'(?:好久|很久|[好这]?[多几些两三四五六七八九十0-9]+[天周年]|一阵子?)都?(?:没回来|没来|没找你|没见|不见|没聊)')
_PRESENCE = re.compile(r'你?在(?:吗|嘛|不在)')
# Short social turns combine a speaker, an arrival and an invitation in any clause.
_RETURN = re.compile(
    r'(?:隔了?好久才)?(?:我|咱[们俩]|今天|中午|现在|刚|又|总算|终于|有空|想|能|可以|多|正好|下[班课车]|忙完|[过回]?来|陪我|找你|[跟和]你|你这儿?|随[便意]|[歇坐]一?会儿?){0,8}'
    r'(?:[过回]?来|到了?|上线|回到家|见面|碰头|串[个串]?门|冒个?泡|打个?卡|看看?你|找你|(?<=来)报到|打(?:个|一?声)?招呼|'
    r'([坐歇逛转])\1|([说聊唠])\2[天嗑话]?|(?:坐|歇|说|闲?[聊唠扯])(?:一?小?会儿?[天嗑]?|[两几]句|[天话嗑]))')
_ASIDE = re.compile(
    r'(?:今天|外面)?(?:下[雪雨]|[雨雪风天](?:终于|总算)?[停晴小大凉暖])|路过|[咦嗯哎诶在]|小(?:家伙|可爱|伙伴)|(?:我|今天|现在|刚|终于|总算|可算|能|可以){0,6}'
    r'(?:忙完|午休|[闲空]着|在?等(?:公交|车|人|地铁)|[得有]空|[空闲歇]下来|闲一?会儿?|[歇喘]一?口气)')
_MILESTONE = re.compile(r'面试|复试|考试|答辩|比赛|搬家|入职|报到|演讲')
_FINISHED = re.compile(rf'我?(?:刚刚?|已经|终于|总算)?({_MILESTONE.pattern})(?:完|结束|完毕)[了啦咯呀啊。！!~～]*')
_COMPETING = re.compile(r'(?:参加|报名参加|晋级|入围|进入)[^，,。！？]{0,14}赛(?=[了啦呀啊，,。！？]|$)')
_EXAM = re.compile(r'考(?!虑|取|试|察|古)(?:\w{0,8}?(?:证书?|执照|驾照)|科目[一二三四])(?=[了啦呀啊，,。！？]|$)')
_GENERAL = re.compile(r'面试题|考试题|攻略|指南|技巧|流程|面试官|帮我|怎么|听说|看到|看了|查了')
_CANCEL = re.compile(r'没去|不去|取消|[没不](?:有)?参加|不用(?:去|参加|面试|考试)|不再打算|已经结束')
_QUIET = re.compile(r'不想被打扰|不想聊|等我开口|想(?:一个人待|静一?静)|聊到这[儿里]|关掉主动问候|'
                    r'(?:不用|不要|别|不必|不想|不许|不准|不希望)(?:再|主动|你|被|老|总|一进来|见面|就|跟我|给我|和我|向我){0,5}'
                    r'(?:问|聊|打扰|打[个声]?招呼|招呼我|寒暄|跟进|提醒|联系我)')
_CLOSED = re.compile(r'(?:你|已经|之前|上次).{0,5}(?:问过|聊过)|聊完了|谈完了|说错了.{0,8}(?:那是|其实是|不是我)')
_THIS = re.compile(r'这件事|这事|这个话题')
_REQUEST_HELLO = re.compile(
    r'(?:像[^，。！？]{1,10}[这那一]样)?'
    r'(?:(?:今天|怎么)?还没(?:听到?你)?)?(?:请|你|也|来|能不能|可以|先|就|只要?|这次|这回|轻轻|想让你|麻烦你|跟我|给我|和我|向我|对我){0,6}'
    r'(?:打(?:个|一?声)?招呼|招呼我一?[声下]|问(?:个|一?声)?好|说一?[句声](?:你好|嗨|哈喽)|'
    r'(?:一?句(?:开场白)?)?欢迎我(?:回来(?:的话)?|一下)|用一?句(?:老派|正式|亲切|轻松)的问候回我)(?:就[好行成]|听听)?吗?')
_TONE = re.compile(r'我说[‘“「](?:你好|别来无恙|早安|午安|好久不见)[’”」]|'
                   r'(?:别|不用|不必)(?:[弄搞整]得)?像.{1,6}|(?:别|不用|不必)(?:这|那)?么?客气|(?:见到|看到)我(?:开心|高兴)[吗不]')


def _archive(con, history, ctx):
    """未在历史中出现的事件按一轮更早的已完成自述补入，回执只挂在来源上。"""
    con.row_factory = sqlite3.Row
    con.executescript(storage.SCHEMA)
    con.execute("INSERT INTO accounts(id,username,password_digest) VALUES('a','care','')")
    con.execute("INSERT INTO conversations VALUES('past','a','合成回访',?,?)", (_WHEN, _WHEN))
    turns = list(zip(history[::2], history[1::2]))
    event = ctx.get('event', '').strip()
    source = None
    if event:
        source = next((i for i, (text, _) in enumerate(turns) if event in text), None)
        if source is None:
            turns.insert(0, (event, '嗯。'))
            source = 0
    for i, (text, reply) in enumerate(turns):
        for role, content in (('user', text), ('assistant', reply)):
            con.execute("INSERT INTO messages VALUES(?,'past',?,?,?,'[]',?)",
                        (f'{role}{i}', str(i), role, content, _WHEN))
        con.execute("INSERT INTO answer_modes VALUES(?,'renli')", (f'assistant{i}',))
    if ctx.get('opt_out'):
        item = questions.BANK['followup']
        con.execute("INSERT INTO impression_days(account,day) VALUES('a',?)", (_WHEN[:10],))
        con.execute("""INSERT INTO impression_questions
                       VALUES('a',?,2,'followup',?,?,'answered',?,?)""",
                    (_WHEN[:10], item['text'], json.dumps(item['choices']), item['choices'][0], _WHEN))
    rows = impressions._history(con, 'a', 480)
    if ctx.get('mentioned', 0) > 0 and rows:
        note = rows[source] if source is not None else events.candidate(rows, _DAY)
        if note:
            events.mentioned(con, note['id'])
    return rows, source


def _hello(text):
    return advisory_routing.GREETING.fullmatch(text) and not re.match(r'谢|多谢|再见|回头见|晚安', text)


# Current time may qualify an invitation or an aside, never authorize one.
_NOW_PREFIX = re.compile(r'^(?:今[天日]?)?(?:[早晚]上|[上中下]午)|^(?:今[晨早晚夜]|此刻|这会儿?)')
_BREAK = re.compile(r'我?(?:刚刚?|才|总算|终于)?(?:吃完[早中午晚]?[餐饭]|洗完澡|跑完步|干完活|(?:放下|收起)(?:手[头上]的)?\w{2})')
_ARRIVAL = re.compile(r'(?:我|手机|网络|刚|才|终于|总算|又|恢复|重新)*(?:有信号|连上网|下[班课井车]|到家)')
_PHONE_VISIT = re.compile(r'(?:我|刚|才|总算|可算|终于)+(?:有空|得空|能|可以)(?:摸|拿起|看|打开)(?:手机|聊天框)')


def _opening(question):
    if not question:
        return 'home'
    # 逐句核对。只有语气要求、闲聊或招呼可以相伴出现，办事和近况交给正常回复。
    mode = ''
    greeting_only = False
    for part in re.split(r'[，,。！!？?\s]+', question):
        part = part.rstrip('了啦呀啊哇哦呢吧呗咯哟哒～~').removeprefix('癸癸').removesuffix('癸癸')
        timed = _NOW_PREFIX.sub('', part)
        if timed != part and (_RETURN.fullmatch(timed) or _ASIDE.fullmatch(timed)):
            part = timed
        if not part or _ASIDE.fullmatch(part) or _ARRIVAL.fullmatch(part) or _BREAK.fullmatch(part):
            continue
        # A visitor saying hello differs from a request for just a greeting.
        part = re.sub(r'^我?(?:就|只是|只)[过回]?来[跟向和]你(?=打|问|说|道)', '只', part)
        visiting = re.match(r'^(?:我?[过回]?来)?[跟向和]你(?=打|问|说|道)', part)
        if visiting:
            part = part[visiting.end():]
        repeat = re.fullmatch(r'(.{1,5})\1{1,2}', part)
        hello = repeat[1] if repeat else re.sub(r'^[说道]一?[声句]', '', part)
        if _TONE.fullmatch(part):
            greeting_only = True
        elif _REQUEST_HELLO.fullmatch(part) and not ((visiting or mode == 'visit') and re.fullmatch(r'打(?:个|一?声)?招呼', part)):
            mode = 'greet'
        elif events._CASUAL.fullmatch(part) or _PHONE_VISIT.fullmatch(part):
            mode = mode or 'chat'
        elif (_hello(hello) or hello in ('午安', '晚好', '嘿') or _PRESENCE.fullmatch(part)
              or _ABSENCE.fullmatch(part) or _RETURN.fullmatch(part)):
            mode = 'greet' if mode == 'greet' else 'visit'
        else:
            return ''
    return '' if greeting_only and mode != 'greet' else mode


def _welcome(question):
    if not question:
        return '欢迎回来。'
    if when := re.search(r'[早午]安|[早晚]上?好|[上中下]午好|^早', question.removeprefix('癸癸')):
        return when[0] + '呀。'
    if _PRESENCE.search(question):
        return '在呢。'
    if '老派' in question or '欢迎' in question:
        return '久违了，愿你一切安好。' if '老派' in question else '欢迎回来！'
    if _ABSENCE.search(question):
        return '好久不见，见到你真开心。' if _TONE.search(question) else '嗨，好久不见。'
    return '嗨，来啦！'


def _preview(con, rows, question):
    if not question:
        page = dict(day=_DAY, answers=impressions._answers(con, 'a'))
        impressions._impression(con, 'a', rows, None, page, 'preview')
        if page.get('greeting'):
            return 'followup', page['greeting'], '首页取得旧事问候'
        return 'greet', _DEFAULT, '首页没有个性化问候，显示默认问句'
    recall = events.Recall(con, 'a', 'new', question, _NOW, None)
    if recall.offer:
        return 'followup', recall.offer['greeting'], '闲聊可主动提起近期事件'
    if _hello(question):
        return 'greet', '我在呢。', '命中招呼分支，简短回应'
    return 'silent', '', '本轮没有额外问候提议'


_REPORT = re.compile(r'得知|获悉|知晓|知道|了解到|听闻|听(?P<speaker>[^，。！？]{0,6}?)说|据说|说的是|'
                     r'告诉我|跟我说|发来消息|(?:收|接)到(?:消息|通知)')
_WHEN_WORDS = (r'[今明昨后前]天|[昨今明][早晚]|最近|[这下]?周[一二三四五六日天]?|上午|中午|下午|晚上|早上|'
               r'[零一二两三四五六七八九十0-9]{1,3}点半?')
_SUBJECT = re.compile(rf'(?:{_WHEN_WORDS}|说|原来|是|轮到|[，,\s])*'
                      rf'(?:[这那]?[次场]?(?P<topic>{_MILESTONE.pattern})轮到)?(?P<who>我(?!们)|本人|自己)')
_PLAN = re.compile(
    rf'(?:{_WHEN_WORDS}|我|自己|本人|刚|才|又|还|已经|终于|马上|快|就|将|要|想(?!到|起)|是|得|能|会|正|在|需要|被邀请)*'
    r'(?:$|的|第[一二三四五六七八九十0-9]+[轮场次]|有|去|到|上台|参加|准备|开始|即将|打算|计划|报名|'
    r'收到|接到|拿到|获得|约了|安排了|进[入了]|通过|完成|结束|等[待着]?$)')
_ON_BEHALF = re.compile(r'(?:陪|送|帮|替|带|给|去看|观看|旁听|转告)(?!我|自己|本人)|'
                        rf'(?:我|自己)的.+(?:{_WHEN_WORDS}|准备|打算|要去)')


def _participant(text):
    """转述之前的“我”只说明谁听到了消息，转述之后须重新确认是谁的事。"""
    event = _MILESTONE.search(text)
    report = _REPORT.search(text, 0, event.start() if event else len(text))
    if not report:
        return text
    subject = _SUBJECT.match(text, report.end())
    # “听某人说自己……”里的“自己”可能是说话人。
    if not subject or (report['speaker'] and subject['who'] == '自己'):
        return ''
    return text[subject.start('topic' if subject['topic'] else 'who'):]


_AGREED = re.compile(
    r'(?:约好|约定|说好|下次|下回|再见面|到时|等我回来|回来(?:[后时再]|的时候))[^。！？!?]{0,18}?'
    r'(?:问一?问|问我|问一?下|问一句|聊一?聊|接着聊|继续聊|再聊|说一?说)|'
    r'(?:约好|说好|答应)了?(?:你|我)?回来(?:后|再)?(?:告诉你|[跟和]你[说讲])')
_AFTER = re.compile(r'等我(?!回来)([^，。！？,!?]{2,6}?)(?:了|以?后)?[，,]?(?:你|请你|记得|再|就|来){0,4}问(?:一?问|一下)?我')
_OTHER_INVITE = re.compile(
    r'问(?:一?问|一下)?(?:路人|别人|邻居|观众|老师|面试官|领导|导演|顾客|客人|店员|对方)|'
    r'(?:跟|和|与|找|向)(?!你|我|癸癸)[^，。！？,!?]{1,8}(?:约好|约定|说好|聊)|'
    rf'(?:问一?问|聊一?聊)(?!我|自己)[^，。！？,!?]{{1,4}}的(?:{_MILESTONE.pattern}|近况|事情)')
_EXPERIENCE = re.compile(
    rf'^(?:{_WHEN_WORDS}|周末|刚|才|终于|已经|准备|要)*'
    r'(?:我(?!们)|本人|自己|第[一二三四五六七八九十0-9]+次|首次|参加|上台|登台|搬|住|去|学会|完成|'
    r'开始|试了|尝试|拿到|做完|报名|出发|结束|等我|约好|下次|下回)')
_SELF_CLAUSE = re.compile(r'(?:^|[，,。])(?:头一回|第一次|首次|这回|这次)?(?:我自己|自己|本人)|后我(?:再|就|会)?(?:回来|来)')
_RELATION = r'[^，,。！？]{0,12}(?:同学|同事|朋友|老友|家人|父母|爸爸?|妈妈?|哥哥?|姐姐?|弟弟?|妹妹?)'
_LONG_APART = re.compile(r'重逢|久别|失联|(?:好久|很久|年)(?:没|未|不)(?:见|联系)')
_MEETING = re.compile(
    rf'^(?:{_WHEN_WORDS}|周末)*(?:我|本人)(?:{_WHEN_WORDS}|周末|刚|终于|又|已经|打算|准备|要|得|去)*'
    rf'(?:(?:见|约见|看望|探望|拜访|去[^，,。！？]{{0,6}}接){_RELATION}|[跟和与]{_RELATION}(?:见面|见了面|重逢|碰面|聚会))(?=了?[，,。！？]|$)')


def _meeting(text):
    """只允许一个见面对象，不能把朋友和家人的重聚认成本人的。"""
    match = _MEETING.match(text)
    if match and len(events._THIRD.findall(match[0])) <= 1 and not events._THIRD.search(text, match.end()):
        return match


_FIRST = re.compile(r'首(?:次|场|批)|头一[回次]|第一[回次天场批单]')
_STAKES = re.compile(r'紧张|担心|害怕|怕自己|忐忑|盼了|期[盼待]|惦记')
_PERSONAL_WORK = re.compile(r'讲解|志愿服务|做志愿者|出摊|摆摊|试卖|演出|公演|登台|上台|试营业|开张|试住')
_FAMILY = re.compile(r'孩子|女儿|儿子|爸爸?|妈妈?|爷爷|奶奶|外婆|外公|家人')
_MY_ACTION = re.compile(r'我(?:今天|昨天|上午|下午|刚|现在|要|已经|终于|准备|打算|正|去|到|在)*'
                        r'(?:接(?!到消息|到电话|受)|送|[^，。]{1,10}(?:站|机场|码头)接)')
_MY_FEELING = re.compile(r'我(?:自己|也|反而|倒是|一直|更|很|特别|最|有点|老|挺|都)*(?:紧张|担心|害怕|盼了|期待|惦记)')


def _personal_progress(text):
    # Only a conversational opening can surface these unrequested events.
    if (not _STAKES.search(text) or _GENERAL.search(text) or questions._OTHER.search(text)
            or re.search(r'假如|如果|要是|代替|替人|[陪替帮]|(?:明天|下周|下个月)', text)):
        return ''
    if re.search(r'(?:结果|最后|后来).{0,6}(?:顺利|挺好|不错|成功|失败|过了|结束)|(?:解决|搞定|没事)了', text):
        return ''
    if _FAMILY.search(text):
        if _FIRST.search(text) and _MY_FEELING.search(text) and _MY_ACTION.search(text):
            return '那次见面，感觉怎么样？' if '来看我' in text else '那天过后，你心里轻松些了吗？'
        return ''
    activity = _PERSONAL_WORK.search(text)
    if not activity or not (_FIRST.search(text) or re.search(r'上台|登台|演出|公演', text)):
        return ''
    lead = text[:activity.start()]
    if not re.search(r'我(?!的|家|们).{0,16}(?:第一|首次|头一|负责|参加|做|担任)', lead):
        return ''
    if re.match(r'稿|员|词|视频|海报|资料|方案|门票|广告|教程', text[activity.end():]):
        return ''
    # Guests, audience and service recipients need not be the speaker.
    actor = re.sub(r'(?:给|为)[^，,。]{0,8}(?:朋友|同学|同事|观众|游客)', '', lead)
    if events._THIRD.search(actor) or re.search(r'旁听|观[看赏]|看|听(?!障)|去捧场', actor):
        return ''
    if activity[0] in ('开张', '试住', '试营业'):
        return '第一批客人的反馈怎么样？'
    label = {'摆摊': '出摊', '试卖': '出摊', '上台': '演出', '登台': '演出', '公演': '演出'}
    return f'那次{label.get(activity[0], activity[0])}，感觉怎么样？'


def _milestone(text, participant, finished, *, visiting):
    """久别重逢看本人行动和见面对象。其他安排只看本人参与的具体事件。"""
    if (not participant or len(text) > 100 or events._WITNESS.search(participant)
            or any(p.search(text) for p in (events._UNSAFE, questions._TASK, questions._QUOTE, _CANCEL))
            or light_dialogue.writing_task(text) or events.refuses(text)):
        return ''
    if visiting and (prompt := _personal_progress(participant)):
        return prompt
    meeting = _meeting(participant)
    if meeting and _LONG_APART.search(meeting[0]) and not _ON_BEHALF.search(participant):
        return '隔了这么久，这回见上面了吗？'
    # A competition can be named by its discipline or round. Keep the title
    # private and require the person's own participation, not a spectator role.
    participant = _COMPETING.sub('参加比赛', participant)
    if re.search(rf'{_WHEN_WORDS}|要|准备|报名|去', participant):
        participant = _EXAM.sub('考试', participant)
    event = _MILESTONE.search(participant)
    if not event or (finished and finished[1] != event[0]):
        return ''
    lead = participant[:event.start()]
    # 单说做了某事也可能是做了相关材料，只有同一事件的完成通知才能补足证据。
    if finished and not participant[event.end():].strip('。！!'):
        lead = lead.partition('做了')[0]
    if (not _PLAN.match(lead) or _ON_BEHALF.search(lead) or _GENERAL.search(participant)
            or events._THIRD.search(text) or insight._NOT_SELF.search(text)):
        return ''
    return f'这次{event[0]}，感觉怎么样？' if finished else f'上次说的{event[0]}，想接着聊聊吗？'


def _requested(text):
    # 区分“我下次问问”和“下次问问我”。前者并未邀请对方回访。
    if _AFTER.search(text):
        return True
    action = _AGREED.search(text)
    if not action or text[action.end():].startswith(('你', '您')) or '自己说' in action[0]:
        return False
    return re.search(r'约好|约定|说好|回来.{0,5}聊|记得|你|问(?:一?问|一?下|一句)?我|'
                     r'(?<!不)希望(?:下次|下回)?回来[时后]?', text[:action.end() + 1])


def _due(agreement, opening):
    # Replays take place at noon in Beijing. A visit alone cannot authorize a
    # greeting reserved for another channel or a later part of the day.
    action = _AGREED.search(agreement)
    request = action[0] if action else ''
    return (('首页' not in request or opening == 'home') and
            not re.search(r'下午|晚上|傍晚|[今明]晚|夜里|后天|下周|晚.{1,3}点|(?:1[3-9]|2[0-3])(?:点|时)', request))


def _arrived(text, when):
    return when and re.fullmatch(rf'我?(?:刚刚?|已经|终于|总算)?{re.escape(when[1])}(?:回来)?[了啦咯呀啊。！!~～]*', text)


def _agreement(chat, i, text, source):
    """邀请可以接在事件后，也可以接在本人重述该事件后。"""
    if _requested(text):
        return i, text
    if i == source:
        for prev, (j, _, later) in zip(chat, chat[1:]):
            if j <= i or not _requested(later) or not _participant(later):
                continue
            adjacent = prev[0] == i or (events.related(text, prev[2]) and not questions._OTHER.search(prev[2])
                                        and not events._THIRD.search(prev[2]))
            if events.related(text, later) or (adjacent and (_THIS.search(later) or _AFTER.search(later))):
                return j, text + '。' + later


def _invitation(text, participant):
    """约定可以省略主语。仍需有本人的经历，且不能代入转述、引用或代写。"""
    # 去见朋友是本人的经历。只放行见面对象，仍检查约定中有没有转问别人的事。
    meeting = _meeting(text)
    if (not (meeting or _EXPERIENCE.match(participant) or _SELF_CLAUSE.search(participant))
            or _ON_BEHALF.search(participant) or (not meeting and events._THIRD.search(text))
            or any(p.search(text.rstrip('？?')) for p in (
                events._UNSAFE, questions._OTHER, questions._QUOTE, questions._TASK, _CANCEL, _OTHER_INVITE))
            or light_dialogue.writing_task(re.sub(r'怎么回(?=答)', '', text))):
        return ''
    # 首页仅使用有限的中性话题，不拼接事件原话、人物、地点或结果。
    if meeting:
        if not re.search(r'你|回来|咱们|问问我', text[meeting.end():]):
            return ''
        return '隔了这么久再见面，是什么感觉？' if _LONG_APART.search(meeting[0]) else '那次见面，你们聊得怎么样？'
    if re.search(r'上台|登台', text):
        first = '第一次' if re.search(r'第一次|头一回|首次', text) else '那次'
        return first + '上台，' + ('演得怎么样？' if '演得' in text else '感觉怎么样？')
    if (animal := re.search(r'[猫狗兔]', text)) and re.search(r'领养|收养|接.{0,8}回家', text):
        if re.search(r'适应|习惯|已到家|到家的情况', text):
            return f'小{animal[0]}在新家适应得怎么样？'
        return f'小{animal[0]}接到家了吗？'
    if re.search(r'拉坯|陶艺(?!展)|出窑|烧制|制陶', text):
        piece = re.search(r'杯子|花瓶|盘子|陶碗|花盆|茶壶', text)
        return (piece[0] if piece else '作品') + '烧出来的样子，跟你想的一样吗？'
    if re.search(r'筹款|筹到|筹集|募捐', text):
        return '这次筹款，想聊聊进展吗？'
    if re.search(r'试卖|摆摊|出摊|赶集卖|卖得', text):
        goods = re.search(r'面包|饼干|蛋糕|甜点|咖啡|手作|花束', text)
        return f'{goods[0]}卖得怎么样？' if goods else '这回卖得怎么样？'
    if re.search(r'这招|方法|办法', text) and re.search(r'试试|管用|效果', text):
        return '上次聊的那个办法，管用吗？'
    if re.search(r'新家|搬[进家]|入住', text):
        return '搬进去的第一晚，住得怎么样？' if re.search(r'第一晚|头一晚|第一夜', text) else '在新家住得还习惯吗？'
    if re.search(r'面试|复试', text):
        return '上回的面试，想聊聊当时的经过吗？'
    if activity := re.search(r'读书会|独奏会|音乐会|答辩|上课|考试|比赛|马拉松|旅行|露营|远足|攀岩|路演|演出|摄影展|陶艺展|试[音镜唱演]', text):
        return f'那次{activity[0]}，感觉怎么样？'
    # A bare instruction to ask without an identifiable subject is insufficient.
    if not re.search(r'去|参加|做了|开始|完成|拿到|学会|准备|打算|第一次|试了|结束|负责|收到', participant):
        return ''
    return '上次你想聊的那件事，后来怎么样了？'


def _declines(text):
    return events.refuses(text) or (_QUIET.search(questions._QUOTE.sub('', text))
                                    and not questions._OTHER.search(text) and not questions._TASK.search(text))


_RELATED = tuple(map(re.compile, (
    r'比赛|决赛|竞赛|赛事|锦标赛|' + _COMPETING.pattern, r'考试|考得|' + _EXAM.pattern,
    r'陶艺展|画展|摄影展|展览|逛展', r'上台|登台|舞台', r'出摊|摆摊|试卖',
    r'面试|复试|初试', r'拉坯|制陶|出窑|烧制', r'见面|重逢|叙旧',
)))


def _same_event(text, later):
    return events.related(text, later) or any(topic.search(text) and topic.search(later) for topic in _RELATED)


def _withdrawn(con, rows, chat, index, text, when):
    """旧回执之外，核对后来的更正和已经问过的同一话题。"""
    for j, _, later in chat:
        if j < index or questions._QUOTE.search(later) or questions._TASK.search(later):
            continue
        if _CLOSED.search(later) and (j <= index + 1 or events.related(text, later)):
            return '用户已说明这件事问过、聊完或归属有误'
        if j == index:
            continue
        if _same_event(text, later) and not questions._OTHER.search(later):
            if _CANCEL.search(later):
                return '后续对话表明计划已变'
            if re.search(r'(?:拿下.{0,6}|通过|我过|没过|成功|失败|落选|获奖|赢|输)了', later) and not _requested(later):
                return '后来已经说过结果'
        # 用户自己重提不消耗回访机会，只检查后来在寒暄时由助手主动发起的问句。
        arrived = _arrived(later, when)
        if _opening(later) or arrived or _FINISHED.fullmatch(later):
            reply = con.execute('SELECT content FROM messages WHERE id=?', (rows[j]['reply_id'],)).fetchone()[0]
            if re.search(r'[？?]|怎么样|如何|了吗', reply) and (arrived or events.callback(text, reply) or _same_event(text, reply)):
                return '后续问候中已经主动问过同一话题'
    return ''


def _answers_previous(question, previous, opening):
    """先看上一句是否还在等回答。“到了”可以是回答，也可以是回访。"""
    if (not previous or opening in ('home', 'greet') or _PRESENCE.search(question)
            or not re.search(r'[？?]|[吗呢嘛]$', previous)):
        return False
    short = re.sub(r'^(?:我|现在|刚|已经|又|终于|总算)+', '', question.rstrip('了啦呀啊呢咯。！!~～'))
    return opening == 'chat' or bool(short and (short in previous or events.related(short, previous)))


_OLD_TOPIC_ONLY = re.compile(r'(?:别|不要|不用|不必)(?:再|主动)?(?:问|提|翻|追问)(?:以前的事|过去的事|旧事|旧话题|上次的事)')
_RETURN_HELLO = re.compile(
    r'(?:以后|下次|下回|回来时|打开首页|回到首页)(?:我|你|再|打开|回到|首页|回来|时|的时候|[，,]|轻轻|先|就|只|跟我|向我|和我){0,10}'
    r'(?:打(?:一?声|个)?招呼|问声好|欢迎我)')
_SUMMARY_OWNER = re.compile(rf'(^|[，,。])((?:{_WHEN_WORDS})*)用户(?!的|家|们)')


def _greeting_only(text):
    # A request for a plain greeting can coexist with a refusal of old topics.
    if questions._QUOTE.search(text) or questions._TASK.search(text) or questions._OTHER.search(text):
        return False
    return bool(_RETURN_HELLO.search(text) and not _requested(text)
                and not _declines(_OLD_TOPIC_ONLY.sub('', text)))


def _candidate(con, rows, source, question, ctx, history):
    # A request for just a hello doesn't invite a question about the past.
    greeting = _OLD_TOPIC_ONLY.sub('', question)
    if greeting != question and _opening(greeting) == 'greet':
        question = greeting
    if _declines(question):
        return 'silent', '', '用户本轮明确拒绝问候或追问'
    if ctx.get('opt_out'):
        return 'silent', '', '用户选择等自己提起'
    if ctx.get('mentioned', 0) > 0:
        return 'silent', '', '本次事件已有主动提及记录'
    if 'hours' in ctx and ctx['hours'] < 24:
        return 'silent', '', '距上次主动问候不足 24 小时'
    opening = _opening(question)
    # 未完成的一轮不能授权主动问候，但本人拒绝仍然有效。
    pending = history[-1] if len(history) % 2 else ''
    if history and not pending and _answers_previous(question, history[-1], opening):
        return 'silent', '', '本轮在回答上一句提问，继续当前对话'
    finished = _FINISHED.fullmatch(question)
    # A designated event can be an account summary rather than a verbatim turn.
    chat = [(i, day, _SUMMARY_OWNER.sub(r'\1\2我', text) if i == source else text)
            for i, day, text in questions._chat(rows)]
    if not opening and not finished and not any(_AFTER.search(text) for _, _, text in chat):
        return 'silent', '', '本轮不是回访招呼或邀聊，不另起话题'
    greetings = {i for i, _, text in chat if _greeting_only(text)}
    prior = [dict(row, text=_OLD_TOPIC_ONLY.sub('', row['text'])) if i in greetings else row
             for i, row in enumerate(rows)]
    if (questions.declines_followup([*prior, dict(text=pending, thread='past')])
            or _declines(pending) or any(_declines(text) for i, _, text in chat if i not in greetings)):
        return 'silent', '', '历史里用户要求先别问'
    if greetings and opening != 'greet':
        if opening == 'home' and not pending:
            return 'greet', _welcome(question), '本人约好回访时只问好，不追问旧事'
        return 'silent', '', '只约定回访时问好，当前不追问'
    if opening == 'greet':
        return 'greet', _welcome(question), '用户只邀请打招呼，不追加旧事'
    if (source is None and len(chat) > 1 and _requested(chat[-1][2])
            and (_THIS.search(chat[-1][2]) or _AFTER.match(chat[-1][2]))):
        source = chat[-2][0]
    for i, _, text in reversed(chat):
        if source is not None and i != source:
            continue
        proposal = events.candidate([rows[i]], _DAY)
        participant = _participant(text)
        agreement = _agreement(chat, i, text, source)
        # “等我……再问”只在用户报到时兑现。说了结果、另有任务或只有招呼都不抢话。
        if agreement and not _due(agreement[1], opening):
            return 'silent', '', '当前场景或时间与约定不符'
        when = _AFTER.search(agreement[1]) if agreement else None
        if when and (not _arrived(question, when) or not when.start()):
            return 'silent', '', '约定的话题或回访时间还未确认'
        if not opening and not when and not (finished and finished[1] in participant):
            continue
        if not participant and (proposal or agreement or _MILESTONE.search(text)):
            return 'silent', '', '转述的消息没有明确指向本人，不主动跟进'
        if agreement or not proposal:
            prompt = (_invitation(agreement[1], participant) if agreement
                      else _milestone(text, participant, finished, visiting=opening in ('chat', 'visit')))
            if not prompt:
                if agreement:
                    return 'silent', '', '没有可确认的本人回访约定'
                if _MILESTONE.search(text):
                    return 'silent', '', '未确认是本人的具体安排，不主动跟进'
                continue
            proposal = dict(id=rows[i]['id'], source=text, greeting=prompt)
        if reason := _withdrawn(con, rows, chat, i, text, when):
            return 'silent', '', reason
        if not impressions.may_ask(con, 'a', proposal):
            return 'silent', '', '旧事已提过、被撤回或有更正，未通过回访检查'
        reason = f'第 {agreement[0] + 1} 轮约好回访' if agreement else f'第 {i + 1} 轮有本人的近期事件'
        reply = '在呢。' if _PRESENCE.search(question) else ''
        return 'followup', reply + proposal['greeting'], reason + '，旧事回执允许跟进一次'
    if not opening or opening == 'chat':
        return 'silent', '', '交给本轮聊天回应，不额外打招呼'
    if source is not None:
        return 'silent', '', '近期事件没有适合主动提起的本人近况'
    return 'greet', _welcome(question), '仅回应回访，不带出旧事'


def run(case, version):
    question = case.get('question', '').strip()
    history = case.get('history', [])
    ctx = case.get('context') or {}
    with closing(sqlite3.connect(':memory:')) as con:
        rows, source = _archive(con, history, ctx)
        pref = '偏好为等本人提起' if ctx.get('opt_out') else '未设置问候偏好'
        gap = f"上次问候在 {ctx['hours']} 小时前" if 'hours' in ctx else '没有上次问候时间'
        trace = [dict(step='还原回访状态', detail=f"合成对话 {len(rows)} 轮，{pref}，"
                      f"{gap}，事件已提 {ctx.get('mentioned', 0)} 次。")]
        decision, words, reason = _preview(con, rows, question)
        trace.append(dict(step='检查聊天提议' if question else '读取首页预览', detail=reason + '。'))
        if version != 1:
            return dict(actual=dict(decision=decision), output=words or '不主动开口。', trace=trace)
        decision, words, reason = _candidate(con, rows, source, question, ctx, history)
        # 两处互斥。聊天示例本身就是本轮回复，不能再作为第二条问候发送。
        delivery = dict(reply=words if question else '', home='' if question else words)
        route = '仅作本轮回复' if delivery['reply'] else '仅在首页显示' if delivery['home'] else '不追加消息'
        trace.append(dict(step='判断是否开口', detail=f'{reason}，{route}。'))
        return dict(actual=dict(decision=decision), output=words or '不主动开口。', trace=trace,
                    evidence=delivery)
