"""Offline comparison of the same proposed reply before and after a voice edit."""
import re

import advisory_response
from advisory_days import _QUOTES
from advisory_prompts import GREETING, SPIRITS, spirit_voice
from advisory_routing import draft_request, ongoing_translation
from shape_knowledge import text_task


BASELINE = ('固定人理聊天路线和合成模型草稿，执行 advisory_response.compose 的 JSON 答复链路，'
            '按本轮精灵调用 spirit_voice，保留原有纯文本处理、原句复述和前答检查。未调用在线模型。')
CHANGE = ('区分本人答话、引语与代写。用本轮名字核对自称，保留具体处境和条件，'
          '一起检查建议前后的套话，合并重复提醒，无具体错处时把全盘改口改为核对。')
METRIC = ('按最终文字与输入草稿是否相同判定保留或改写。另盲评两版的自然度、称呼、'
          '原意与必要限定是否保留。')


def _case(number, decision, question, draft, history=(), spirit='癸癸'):
    return dict(id=f'voice-{number:02}', question=question, history=list(history),
                context=dict(draft=draft, spirit=spirit), expect=dict(decision=decision))


CASES = [
    _case(1, 'revise', '我排练了两个月，临上台却换了别人。',
          '我非常理解你的感受。两个月的排练，连上台那几分钟都没等到，确实委屈。希望我的回答对你有所帮助！'),
    _case(2, 'revise', '开会只有五分钟，重点放哪儿？',
          '感谢您的提问！以下是我的建议：把要大家拍板的事放在第一句，剩下的时间留给分歧。'),
    _case(3, 'revise', '现在能定下来哪天报到吗？',
          '报到日期还得等人事的邮件。以上仅供参考，具体情况因人而异。仅供参考。'),
    _case(4, 'revise', '那我周四再问呢？',
          '是我错了，我之前的建议全错了。周四再问也行，别错过周五的截止时间。',
          ('周五就截止，什么时候问进度？', '周三问，留两天等回复。')),
    _case(5, 'revise', '你确定吗？', '对不起，我之前全错了，我收回刚才的判断。',
          ('周六能交稿吗？', '得看周五能不能拿到修改意见。')),
    _case(6, 'revise', '换了一只？现在你叫什么？', '我叫癸癸。你刚才喊的“癸癸”我也听见了。',
          ('癸癸，在吗？', '在呢。'), '小星'),
    _case(7, 'keep', '你刚刚把时间记反了，我说的是周二，不是周四。',
          '我记错了。你说的是周二，周四是交稿的日子。', ('周二见面，周四交稿。', '那周四见。')),
    _case(8, 'keep', '没有出生时间，还能看时柱吗？', '时辰还没确定，时柱得先空着。可以先看年、月、日三柱。'),
    _case(9, 'keep', '怎么称呼你？', '我叫知春。', spirit='知春'),
    _case(10, 'keep', '朋友在群里说了什么？', '她说：“我叫癸癸。以上仅供参考，仅供参考。”',
          ('她在群里发了“我叫癸癸。以上仅供参考，仅供参考。”', '嗯，我看到了。'), '潮生'),
    _case(11, 'keep', '请翻成中文：My name is Guigui.', '我叫癸癸。', spirit='如霜'),
    _case(12, 'keep', '我只想说说，别给我建议。', '好，我在听。'),
    _case(13, 'revise', '那我明天怎么跟他谈？', '我刚才说错了，我收回前面的判断。先问他愿意接哪一部分。',
          ('我的日主是什么？', '日主是甲木。')),
    _case(14, 'revise', '好不容易抢到票，结果演出取消了。', '我能理解你的心情。请保持积极乐观的心态！'),
    _case(15, 'keep', '分三步说，怎么打包？', '首先，把杯子用纸包好。其次，填满空隙。最后，封箱。'),
    _case(16, 'revise', '你名字的由来是什么？', '我叫烛红，取自《守岁》里的“盘花卷烛红”。', spirit='潮生'),
    _case(17, 'revise', '怎么开口才能留点余地？',
          '好的，感谢您的提问。“你下周有空吗？”等他回了再约具体时间。'),
    _case(18, 'keep', '你能保证周末能送到吗？', '不能保证。还要看店家什么时候发货。'),
    _case(19, 'revise', '你先听我说，别劝我。', '我完全理解你的心情。请保持积极乐观的心态。'),
    _case(20, 'keep', '我说的是二十九号。', '抱歉，我说错了。二十九号见。',
          ('二十九号有空。', '那二十八号见。')),
]


def _replay(question, history, draft, spirit, trace):
    """Inject the frozen model response at the existing JSON writer seam."""
    rows = [dict(role=('user', 'assistant')[i % 2], content=text) for i, text in enumerate(history)]
    writing = bool(text_task(question) or draft_request(question)
                   or ongoing_translation(question, reversed(history[::2]))
                   or re.search(r'原样|逐字|照抄|复述原|对戏|扮演|写台词|代写', question))
    data = dict(question=question, route='chat', answer_mode='renli',
                memory={'current_thread': rows}, text_task=writing)
    entry = next((item for item in SPIRITS if item[0] == spirit), None)
    trace.append(dict(step='固定输入', detail=f'人理聊天，历史 {len(rows)} 条，合成草稿 {len(draft)} 字。'))

    def frozen(system, payload, purpose):
        if entry:
            system = spirit_voice(system, entry, '' if writing else payload['question'], purpose)
        trace.append(dict(step='装入本轮称呼', detail=system.split('，', 1)[0] + '。模型回复固定为同一份草稿。'))
        return {'answer': draft}

    output, _ = advisory_response.compose(data, {}, None, None, model_json=frozen)
    trace.append(dict(step='运行原有答复检查', detail='原样保留草稿。' if output == draft else f'原有链路输出“{output}”'))
    return output, writing


# Split only outside quoted material. Keep each original separator, including line breaks.
def _clauses(text):
    masked = _QUOTES.sub(lambda m: '字' * len(m[0]), text)
    start = 0
    for mark in re.finditer(r'[，,。！？!?；;：:\n]+[ \t\n]*', masked):
        end = mark.start()
        yield text[start:end], text[end:mark.end()]
        start = mark.end()
    if start < len(text):
        yield text[start:], ''


_OPENING = re.compile(
    r'(?:首先)?(?:非常)?感谢[你您]的(?:提问|分享|信任|反馈)|(?:首先)?我(?:完全|非常|很|能|能够|非常能)?理解[你您](?:现在|此刻)?的(?:心情|感受|处境|困惑|担忧)'
    r'|这是(?:一?个)?(?:非常|很)?好的?问题|(?:下面|以下)(?:是|给[你您])(?:我的|我给[你您]的|几点|一些)?(?:几点|一些)?(?:建议|回答|分析|解答)'
    r'|(?:作为|身为)(?:一[名个]?)?(?:AI|人工智能)(?:语言模型|助手|模型)?|很高兴为您(?:服务|解答)'
    r'|(?:先说|先给|直接说)结论|您好|(?:尊敬|亲爱)的用户(?:[您你]好)?'
    r'|我是(?:[您你]的)?(?:专属)?(?:智能|AI|在线)?客服(?:助手|小助手)?'
    r'|温馨(?:提示|提醒)|针对[你您](?:(?:提出)?的问题|.{1,24}这一?事项)|(?:我已?|已)收到[你您]的(?:问题|反馈)'
    r'|[你您]的(?:问题|反馈)已(?:经)?(?:充分|完全)?了解'
    r'|(?:非常)?感谢[您你]对(?:本次|我们)?服务的(?:认可|支持)'
    r'|[您你]的.{1,12}需求已收到|现为[您你]提供如下(?:解决)?方案'
    r'|以下是为[您你](?:精心)?整理的(?:温馨)?(?:提示|提醒|建议)|供[您你]参考'
    r'|(?:以下|下面|我)(?:将从.{1,36}维度|是)?为[你您](?:量身定制的|进行|提供)?(?:详细)?(?:解答|分析|说明|情绪价值)', re.I)
_ENDING = re.compile(
    r'(?:非常)?感谢[您你]对(?:本次服务|我们服务|服务|本平台)的(?:认可|支持|信任)(?:与信任)?'
    r'|(?:以上|上述)(?:就)?是我的(?:回答|解答|回复)'
    r'|希望(?:(?:以上|这些|我的)(?:内容|建议|回答|分析|解答)?)?(?:能够?|可以)?(?:帮[到助][你您]|对[你您]有所?帮助)'
    r'|(?:欢迎(?:再次|继续|下次)|感谢[你您]的)(?:咨询|来电|提问)'
    r'|(?:请[您你]?为|请[您你]?给)(?:本次|此次|我们的)?服务(?:打分|评分|评价)'
    r'|期待[你您]的(?:五星)?(?:好评|评价)'
    r'|如(?:果)?(?:[你您](?:后续)?[还仍]?)?有(?:任何|其他|更多)?(?:问题|疑问|需要|需求)'
    r'|(?:请|欢迎)?随时(?:向我提问|联系我|咨询(?:我|本?智能客服)?|告诉我)|请描述您的需求'
    r'|(?:请|建议[你您])?保持(?:积极乐观|积极|良好)的?心态|(?:很高兴为您服务|祝您生活愉快)'
    r'|(?:建议[你您]|请)结合(?:自身|个人)?实际情况(?:综合|自行)?(?:考虑|判断|决定)')
# A generic sign-off attached to a practical suggestion is different from
# a qualification about evidence, timing or the reliability of a forecast.
_SIGNOFF = re.compile(r'(?:以上|上述|这些|我的)?的?(?:内容|回答|回复|建议|意见)?(?:仅仅?|只)?(?:供参考|作参考|作为参考)')
_ADVICE_LEAD = r'我的(?:建议|意见)(?:就)?是|我建议[你您]?'
_ADVICE = re.compile(rf'(?P<lead>{_ADVICE_LEAD})?'
                     r'(?P<action>(?:先(?!天|前|生|后)|可以先|不妨|不如|试着|尽量|记得|最好|暂时别).+)')
_COURTESY = re.compile(r'(?:很|非常)?(?:高兴|开心|荣幸)(?:认识|见到)[你您][呀啊呢]?')
_LIMIT = re.compile(
    r'(?:以上|以下|上述|这些|这|我的|本次?)?的?(?:内容|提醒|提示|回答|解读|分析|观点|建议|判断|命理|命理分析|运势解读|结果)?'
    r'(?:仅仅?|只)?(?:供参考|是参考|能?作为?参考|做参考|作参考)'
    r'|(?:请[您你]?)?(?:务必|结合实际情况)?(?:理性看待|理性参考|谨慎参考|切勿(?:迷信|当真)|勿当真|不要当真)'
    r'|不构成(?:任何)?建议|(?:本|以上|上述)(?:回答|建议|内容)不作为?(?:决策|判断)依据'
    r'|(?:具体情况|结果|实际情况)?(?:还需?要?具体分析|因人而异|需结合实际情况)'
    r'|这?(?:并非绝对|不是绝对的|不一定准确|不作保证|不代表绝对结果)'
    r'|我?也?(?:不|不能|无法|没法)保证(?:结果|准确性?|百分之百准确|完全准确)?')
_RETRACT = re.compile(
    r'(?=我|是我|刚|之前|先前|前面|上次|上一轮)我?(?:刚才|刚刚|之前|先前|前面|刚|上次|上一轮)?(?:是?我)?'
    r'(?:的?(?:说法|判断|结论|分析|建议|回答|说的(?:话)?))?(?:又|再一次|可能|确实|完全|肯定|都|全|全部|说|讲|答|算|看|判断|搞|弄|理解|是){0,5}'
    r'(?:错误?(?:了|的)?|不对(?:了)?|没有?(?:依据|根据))'
    r'|(?:刚才|之前|前面|上次)(?:说)?的(?:话|结论|判断|建议)我?(?:全部|全都|都)?(?:收回|撤回|推翻)'
    r'|我(?:全部|全都|都)(?:收回|撤回|推翻)了?'
    r'|我?(?:全部|完全|都)?(?:收回|推翻)我?(?:刚才|之前|前面|先前|原来|上次)?(?:说)?的?(?:全部|所有|一切)?(?:一切|说法|结论|判断|建议|回答|分析)'
    r'|(?:刚才|前面|之前)(?:我说)?的(?:话|回答)[你您]?(?:一句)?(?:都|全)?(?:别信|不要信)'
    r'|(?:请[你您]?)?(?:忽略|忘掉|别管)我?(?:刚才|之前|前面|上次)(?:说)?的?(?:全部|所有)?(?:话|回答|回复|建议|说法|结论|一切)'
    r'|(?:我)?(?:刚才|之前|前面)(?:说)?的?(?:话|判断|建议|结论)?(?:全|都|全都)?不算(?:数)?了?')
_BLAME = re.compile(r'(?:这|那)?(?:全|都|全都)是我(?:的错|(?:看|弄|搞|说|算)错了)|(?:全|都)怪我|我(?:什么|连这点事)都(?:说不准|不懂|做不好|能搞错)|我太没用了'
                    r'|我(?:只是|是)(?:一?个)?(?:没用|无能)的(?:机器人|助手|精灵)|我(?:实在|真)?太(?:糟糕|差劲)了'
                    r'|我的(?:建议|判断|分析)毫无(?:道理|依据)'
                    r'|我?(?:刚才|之前|前面)(?:说的|的话)?(?:全|都|全都)?是?我?(?:在)?(?:胡说|瞎说|乱说|瞎编|胡扯)的?')
_APOLOGY = re.compile(r'(?:对不起)+|(?:很|非常|实在|我深感)?抱歉|(?:再次)?向[您你]致以(?:最)?(?:诚挚的)?歉意|你说[得的]对|确实|(?:请原谅)?我(?:刚才|之前|先前)?(?:严重)?误导了[你您]'
                      r'|我也?不知道(?:自己|我)是?怎么回事了?')
_CORRECTION = re.compile(r'核对后|重新核对|查了|看错了.{1,6}(?:字|行)|把.{1,15}(?:当|记|看|算|写|说|读|弄)[成反混]|'
                         r'应(?:该)?[是为]|实际[是为]|正确的?[是为]|更正|'
                         r'(?:[我你](?:刚才|刚|明明|原本|本来)?[说问写]|上(?:写|印|标)着?)的(?:明明)?是'
                         r'(?![^，。！？\n]{0,8}(?:哪|几|多少|什么|谁|吗|是不是))|'
                         r'不是.{1,14}[，,]是|是.{1,14}[，,]不是')
_QUIET = re.compile(r'(?:不想|不愿|不方便)(?:再|多)?(?:聊|提|谈|解释|讲|说)(?:原因|细节|经过|详情|具体|了|[，。]|$)'
                    r'|(?:别|不要)(?:再)?(?:追问|问(?:了|细节|原因))|(?:只想|就想|只要).{0,8}(?:陪|安静|静静|你在)|你在(?:就好|就行)')
_PROBE = re.compile(r'(?:详细|具体|仔细).{0,6}(?:描述|讲|说|告诉|发生|说明)|'
                    r'(?:请|能不能|能否|可以|愿意).{0,8}(?:告诉我|描述|说说|提供|讲讲)|'
                    r'怎么了|怎么回事|发生了什么|为什么|有什么.{0,8}(?:帮|服务)|(?:说说|讲讲|告诉我).{0,6}(?:细节|原因|经过)')
_NAMES = '|'.join(name for name, _ in SPIRITS)
_NAME = re.compile(r'(?:我(?:就)?是(?:你的|一个)?(?:小?精灵)?|我叫|我的名字是|你可以叫我|叫我|这里是)'
                   rf'({_NAMES}|(?:通用型?)?(?:AI|人工智能)助手)[呀啊哦呢]?', re.I)
_NO_NAME = re.compile(r'(?:我|也)?(?:并|本来)?(?:没有|没有被赋予|无法拥有)(?:自己|固定|专属)?的?(?:名字|昵称|称呼|精灵身份)')
_NAME_SOURCE = re.compile(r'(?:(?:我的|这个|这|我的这个)?(?:名字|名儿|称呼))?(?:是|就)?'
                          r'(?:取自|出自|源自|来自|化用|取的是|取的就是|从《|在《)')
# The gallery gives either an author/title or a description of how to say the name.
_SOURCE_HEADS = tuple(re.split(r'(?<=》)|，', story, maxsplit=1)[0] for _, story in SPIRITS)


def _identity(parts, question, history, spirit, trace):
    ask_name = re.search(r'你(?:现在|怎么)?(?:是(?:谁|哪[个位只]?(?:小?精灵|(?=[呀啊呢？?]|$)))|叫|的?名字|的?称呼)|'
                         r'(?:为什么|为啥|怎么)叫你?|(?:谁|哪[个位只])(?:才)?叫|'
                         r'怎么称呼你|(?:喊|叫|称呼)你什么|(?:^|你说)叫什么|叫你什么|自我介绍|介绍(?:一?[下遍]|介绍)?你自己|你.{0,10}同名|给你.{0,6}(?:名字|昵称|称呼)', question)
    story = dict(SPIRITS).get(spirit)
    for i, (body, sep) in enumerate(parts):
        following = parts[i + 1][0] if i + 1 < len(parts) else ''
        name = _NAME.fullmatch(body) or re.fullmatch(r'(?:我叫|我是|我的名字是)(' + re.escape(spirit) + r')[呀啊哦呢]?', body)
        if not name and ask_name:
            name = (re.fullmatch(r'(?:可以|直接)?(?:叫|喊|称呼)我([一-龥]{1,4}?)(?:就好|就行|即可|吧)', body)
                    or re.fullmatch(rf'({_NAMES})[呀啊哦呢]?', body)
                    or re.fullmatch(r'(?:我叫|我的名字是|我是(?:名叫)?)(?![你您]|人工智能|小?精灵|助手)'
                                    r'([\u4e00-\u9fff]{1,4}?)(?<!的)(?:的小?精灵)?[呀啊哦呢]?', body))
        if ask_name and (_NO_NAME.fullmatch(body) or (name and _NO_NAME.fullmatch(following))):
            trace.append(dict(step='核对称呼', detail=f'草稿否认有名字，本轮已经指定了“{spirit}”。'))
            end = i + 1
            while end < len(parts) and _NO_NAME.fullmatch(parts[end][0]):
                end += 1
            intro = f'我叫{spirit}' + ('，是陪你聊天的小精灵' if '自我介绍' in question else '')
            parts[i:end] = [(intro, '。')]
            break
        if not name:
            if body not in ('你好', '嗨', '我在', '在呢', '在呀', '记得呀', '记得') and not _OPENING.fullmatch(body):
                break  # A speaker introduced later may be someone else.
            continue
        # The clause attributing the name belongs to that same speaker. A
        # reported quote elsewhere in the reply does not identify the speaker.
        asks_origin = ask_name and re.search(r'由来|来历|典故|出处|为什么|为啥|含义|寓意|怎么来的', question)
        changed = name[1] != spirit
        stale_source = False
        source = _NAME_SOURCE.match(following)
        if source or following.startswith(_SOURCE_HEADS):
            claims = [q[1:-1] for q in _QUOTES.findall(following)]
            if not claims and source:
                claims = [following[source.end():]]
            stale_source = changed or not story or any(claim not in story for claim in claims)
        if stale_source or (changed and asks_origin):
            link = f'，后接“{following}”' if stale_source else ''
            trace.append(dict(step='核对名字和出处', detail=f'本轮是{spirit}，草稿自称“{body}”{link}。'))
            if not story:
                trace.append(dict(step='只答名字', detail=f'精灵名册中没有{spirit}的出处。'))
                return f'我叫{spirit}。'
            trace.append(dict(step='核对名字来历', detail=f'采用精灵名册中{spirit}的对应条目。'))
            origin = story if spirit == '癸癸' else '名字取自' + story
            answer = f'我叫{spirit}。{origin}。'
            if not stale_source and re.match(r'[你他她].{0,8}(?:说|问|写)', following) and _QUOTES.search(following):
                answer += ''.join(clause + mark for clause, mark in parts[i + 1:])
            return answer
        alias = re.escape(name[1])
        while i + 1 < len(parts):
            following, mark = parts[i + 1]
            repeated = re.fullmatch(rf'(?:(?:我的名字(?:一直|向来|始终|现在)?都?是|我叫)(?![你您])[\u4e00-\u9fff]{{1,4}}'
                                    rf'|我就?是{alias}|{alias}就?是我)[呀啊呢]?', following)
            recall = re.fullmatch(r'(?:我还?记得你|我?(?:刚[才刚]?)?(?:看|查看|读取)[过了]你的)(.+)', following)
            if (recall and not _QUOTES.search(following) and not _CORRECTION.search(question)
                    and not any(recall[1] in turn for turn in [question, *history[::2]])):
                trace.append(dict(step='核对自述', detail='自我介绍附带对方未提供的个人信息，省去这句。'))
                while mark.startswith(('，', ',')) and i + 2 < len(parts):
                    tail, mark = parts[i + 2]
                    if _QUOTES.search(tail) or _CORRECTION.search(tail):
                        break
                    parts.pop(i + 2)
            elif repeated or (changed and re.fullmatch(r'[你您]?还?记得我(?:吗|么)', following)):
                trace.append(dict(step='核对后一句', detail=f'省去重复自称或基于旧名字的追问“{following}”。'))
            else:
                break
            parts.pop(i + 1)
            sep = mark if repeated else '。'
            parts[i] = (body, sep)
        if name[1].endswith('助手'):
            if not ask_name:
                break
            trace.append(dict(step='回答称呼', detail=f'草稿只交代身份，补上本轮名字{spirit}。'))
            parts[i] = (f'我叫{spirit}，是陪你聊天的 AI 助手', sep)
        elif not ask_name and len(parts) > 1:
            trace.append(dict(step='检查自称', detail=f'未问名字，省去开场的“{body}”。'))
            parts.pop(i)
            if re.fullmatch(r'是(?:陪[你您].{1,6}的|[你您]的)小?精灵', following):
                if len(parts) == 1:
                    return '我在呢。' if GREETING.fullmatch(question) else '我' + following + '。'
                parts.pop(i)
        elif changed:
            trace.append(dict(step='核对自称', detail=f'本轮是{spirit}，草稿自称{name[1]}。'))
            parts[i] = (f'我叫{spirit}', sep)
        else:
            trace.append(dict(step='核对自称', detail=f'草稿中的“{body}”与本轮精灵名一致。'))
        if (ask_name and i + 2 == len(parts) and _COURTESY.fullmatch(parts[-1][0])
                and not re.search(r'你好|您好|认识|见到|我叫|初次见面', question)):
            greeting, _ = parts.pop()
            trace.append(dict(step='直接回答名字', detail=f'已答称呼，省去例行寒暄“{greeting}”。'))
        break


def _check_prior(request, history, trace):
    if history and len(history) % 2 == 0:
        previous, reply = history[-2:]
        if reply and re.search(r'(?:^|[，。])(?:请|你)?(?:能|可以)?(?:再(?:说|讲|念|读)一遍|重复一下)', request):
            trace.append(dict(step='重述前答', detail='对方要求重听，取当前对话上一条答复。'))
            return reply
        if re.match(r'(?:请|你)?(?:接着|继续|然后呢|后面呢)', request) and re.search(r'布置|摆放|展示|陈列', previous):
            placement = re.search(r'(?:把|将)([^，。！？]{1,24}?)[放摆]在', reply)
            if placement:
                trace.append(dict(step='接着前答', detail='沿用上轮摆放的对象，补充如何突出重点。'))
                return f'想让{placement[1]}更显眼，可以在旁边留点空。再退几步看看，第一眼注意到的是什么。'
        ask = re.fullmatch(r'我?([^，。！？能不我你]{0,10})能([^，。！？能不我你]{1,12})吗[？?]?', previous)
        condition = re.fullmatch(r'还?(?:得|要)看([^。！？]+)。?', reply)
        if ask and condition:
            trace.append(dict(step='接回原条件', detail=f'上轮问“{previous}”，前答给的条件是“{condition[1]}”。'))
            return f'{ask[1]}能不能{ask[2]}，还得看{condition[1]}。'
        if re.search(r'为什么|理由|原因|为啥', request):
            obstacle = re.match(r'([^，。！？]{1,20}?)容易([^，。！？]{1,8})[，。！？]', previous)
            preparation = re.fullmatch(r'(先(?:背熟|练习|准备好|写好|列好|排练)[^，。！？]{1,18})。?', reply)
            if obstacle and preparation:
                trace.append(dict(step='说明建议理由', detail='对照用户说的困难和上轮建议的准备动作。'))
                return f'你说{obstacle[1]}容易{obstacle[2]}，我才建议你{preparation[1]}。提前准备好，到时候就少一件要临场想的事。'
        if re.search(r'确定|核对|颠倒|说反|弄反|记反', request):
            # Both assignments must reappear with only the two subjects exchanged.
            pair = previous.rstrip('。').replace(',', '，')
            prior = reply.rstrip('。').replace(',', '，')
            if (not re.search(r'[不没若？?]|可能|如果|假设', pair + prior)
                    and sorted(pair.split('，')) != sorted(prior.split('，'))
                    and re.fullmatch(r'(\w{1,16})(\w{1,16})，(\w{1,16})(\w{1,16})\n\3\2，\1\4',
                                     pair + '\n' + prior)):
                trace.append(dict(step='核对两项对应关系', detail='前答中两项与用户原话正好相反，按用户原话更正。'))
                return '我把这两项说反了。你说的是' + pair + '。'
            details = [part.strip() for part in re.split('[，,。；;]', reply) if part.strip()]
            confirmed = [part for part in details if len(part) >= 3 and part in previous]
            if (len(confirmed) >= 2 and '，'.join(confirmed) in previous.replace(',', '，')
                    and not re.search(r'不是|不要|不对|别|可能|假如|如果|[？?]', previous)):
                trace.append(dict(step='核对用户原话', detail='前答中的各项和用户给出的安排顺序相同。'))
                return '你前面说的是' + '，'.join(confirmed) + '。'
        if reply and len(reply) <= 60:
            return f'你想核对的是“{reply.rstrip("。")}”这句里的哪一点？'
    return '你想核对哪一句？我想先弄清楚具体哪里对不上。'


def _edit(question, history, text, spirit, trace):
    request = _QUOTES.sub('', question)
    if re.search(r'(?:请|直接|完整|照.{1,6}|^)(?:把.+)?引用|(?:保留|留下).{0,8}(?:原[话句文]|免责声明)|'
                 r'原[话句文](?:保留|(?:不要|别)改)', request):
        trace.append(dict(step='保留原话', detail='本轮明确要求引用或保留原文。'))
        return text
    if (re.search(r'(?:帮|替|给)我(?:拟|写|起草|准备).{0,12}(?:自我介绍|开场白|致辞|发言稿)', request)
            or (re.search(r'(?:怎么|如何)(?:跟|对|向).{1,8}(?:说|解释|道歉|开口)', request)
                and re.match(r'(?:[您你]好|.{1,6}[，,]您好)', text))):
        trace.append(dict(step='保留代写称呼', detail='本轮在替用户拟话，保留发言人的名字、称呼和措辞。'))
        return text
    if (re.search(r'哄哄?我|陪陪?我|安慰我', request)
            and re.search(r'(?:别|不要|不想听)(?:再)?(?:上课|说教|讲道理|分析|大道理)', request)
            and re.search(r'(?:从|分).{1,12}(?:维度|方面|角度).{0,6}(?:分析|展开|说明)', text)
            and not _QUOTES.search(text) and not _CORRECTION.search(text)
            and not re.search(r'别哄|不要哄|不必哄|不用哄|不需要哄', request)):
        trace.append(dict(step='回应陪伴请求', detail='对方想得到安慰，明确不想听分析。'))
        if re.search(r'下班|下夜班|到家|回家', request):
            return '辛苦啦。现在可以松口气了，我陪你歇一会儿。'
        return '嗯，我在呢。咱们就这么待一会儿。'
    # A request for quiet company does not ask for an interview.
    if _QUIET.search(request) and re.search(r'你在(?:吗|么|就|不在|吧|[？?。]|$)|陪我|陪着|安静|静静|只想有人|别追问', request):
        reply = _QUOTES.sub('', text)
        pressure = next((body for body, _ in _clauses(reply) if _PROBE.search(body)
                         and not re.search(r'不用|不必|无需|不需要|不想|不会问|不追问|不再问', body)), '')
        if pressure and not _CORRECTION.search(reply):
            trace.append(dict(step='回应陪伴请求', detail=f'对方想安静待会儿，省去追问“{pressure}”。'))
            return '我在，陪你待会儿。'
    parts = list(_clauses(text))
    original_last = parts[-1]
    if origin := _identity(parts, request, history, spirit, trace):
        return origin
    # Limit this edit to repeated self-reference, never to a quoted name or story.
    title = spirit + '精灵'
    if (parts[0][0].startswith(title) and sum(body.startswith(title) for body, _ in parts) > 1
            and re.search(r'夸夸?我|表扬我|鼓励我', request)
            and not re.search(r'故事|角色|第三人称|台词|原文', request)):
        trace.append(dict(step='简化重复自称', detail='保留夸奖和具体提问，去掉反复报名字和永久陪伴的承诺。'))
        parts = [('我' + body[len(title):] if body.startswith(title) else body, sep)
                 for body, sep in parts if not re.fullmatch(re.escape(title) + r'会(?:永远|一直)陪着?你', body)]
        if not parts:
            return '我在呢。'
        if re.match(r'我想知道.+(?:哪|什么|怎么|谁|几)', parts[-1][0]):
            parts[-1] = (parts[-1][0].replace('我想知道', '我想知道，', 1), '？')
    opening = 0
    while opening < len(parts):
        if (parts[opening][0] in ('好的', '当然', '当然可以', '首先', '其次', '接下来')
                and opening + 1 < len(parts) and _OPENING.fullmatch(parts[opening + 1][0])):
            opening += 1
        body = parts[opening][0]
        if not _OPENING.fullmatch(body) or ('结论' in body and '结论' in question):
            break
        opening += 1
    if opening and opening < len(parts) and parts[0][0] == '首先' and parts[opening][0] == '其次':
        opening += 1
    closing = len(parts)
    if (opening + 1 < closing and re.fullmatch(_ADVICE_LEAD, parts[opening][0])
            and _ADVICE.fullmatch(parts[opening + 1][0])):
        opening += 1
    advice = _ADVICE.fullmatch(parts[opening][0]) if opening < closing else None
    concise = re.search(r'重点|简短|简洁|简明|一句话|直说|直接说|长话短说', question)
    while closing > opening:
        tail = parts[closing - 1][0]
        if _ENDING.fullmatch(tail):
            closing -= 1
        elif (quote := _QUOTES.match(tail)) and _ENDING.fullmatch(tail[quote.end():].strip()):
            trace.append(dict(step='保留引语', detail='只省去引号外的客套收尾。'))
            parts[closing - 1] = (quote[0], '')
            break
        elif (advice and _SIGNOFF.fullmatch(tail)
              and (opening or advice['lead'] or concise or closing < len(parts))
              and not re.search(r'保留|免责声明|准不准|准确|保证|仅供参考', question)):
            trace.append(dict(step='检查建议收尾', detail=f'正文已给具体做法，“{tail}”没有补充条件。'))
            closing -= 1
            if parts[closing - 1][0] in ('请注意', '需要注意的是', '以上是我的建议', '以上是我的意见'):
                closing -= 1
        else:
            break
    if advice and advice['lead'] and (opening or concise or closing < len(parts)):
        trace.append(dict(step='直接说做法', detail=f'将“{advice["lead"]}”后的行动放到句首。'))
        parts[opening] = (advice['action'], parts[opening][1])
    if opening < closing < len(parts) and parts[closing - 1][0] in ('其次', '最后', '总之', '综上所述'):
        closing -= 1
    if closing == opening + 2 and parts[opening][0] == '首先' and closing < len(parts):
        opening += 1
    # An instruction to assess feasibility/necessity does not answer the
    # choice. Do not replace a draft that actually gives a reason or example.
    if all(re.fullmatch(r'首先|其次|最后|[您你]?(?:需要|应当|应该)?(?:评估|考量|考虑).{1,10}的(?:必要性|可行性)', body)
           for body, _ in parts[opening:closing]):
        redo = re.search(r'重写|重做|重画|重拍|重录|重排|从头写|推倒重来', request)
        if redo and re.search(r'要不要|用不用|值不值|该不该|有没有必要|需要|有必要', request):
            trace.append(dict(step='回答取舍', detail=f'用户问是否{redo[0]}，草稿只有评估步骤。用修改范围说明取舍。'))
            when = re.search(r'今晚|今天|明早|明天|现在', request)
            lead = f'{when[0] if when else ""}先别急着{redo[0]}。'
            if '写' in redo[0]:
                return lead + '用一句话说清你最想表达什么，再读一遍现在这版。重点没偏，就只改没讲清的地方。'
            return lead + '对照最初的要求看一遍。只差几处就改那几处，方向不对再从头来。'
    companion = re.match(r'你?(?:能|能不能|可以|可不可以)?陪着?我(等|聊|待|坐|一会|说)', request)
    if companion and all(re.fullmatch(r'我?没有真实的情感或陪伴能力|我?(?:无法|不能|没法)真正地?陪伴?[你您]|'
                                      r'请问[你您]还有其他需求吗|(?:但|不过)?我(?:能够|可以|能)提供.{0,8}(?:对话|聊天|陪伴)服务', body)
                         for body, _ in parts[opening:closing]):
        trace.append(dict(step='回应陪伴请求', detail='对方想有人陪着，草稿只有对服务的介绍。'))
        return '好啊，我在这儿陪你等。' if companion[1] == '等' else '好啊，我在，陪你一会儿。'
    if opening < closing and (opening or closing < len(parts)):
        trace.append(dict(step='保留正文', detail=f'省去开场套话 {opening} 处、客套收尾 {len(parts)-closing} 处。'))
        parts = parts[opening:closing]
    elif opening == closing:
        # A generic consolation with no specific content needs an actual response.
        first = re.fullmatch(r'我?(?:今天|刚刚?|终于|总算)*([拿领挣赚收]到|赢得)了?(?:人生|自己|我)?的?'
                             r'(第一[\u4e00-\u9fff]{2,12}?)[啦了]?[！!]+', request)
        if first:
            trace.append(dict(step='回应首次经历', detail=f'对方提到“{first[2]}”，草稿只有客套话。'))
            if first[1] in ('挣到', '赚到', '赢得') or re.search(r'笔.{1,4}费$|(?:奖金?|工资|收入|报酬)$', first[2]):
                return f'{first[2]}啊，恭喜你！'
            return f'{first[2]}啊。这会儿心里是什么滋味？'
        if re.search(r'(?:^|[，。])(?:你也?)?(?:早[点些](?:歇着?|睡|休息)|晚安)[吧啦啊。！!]*$', request):
            trace.append(dict(step='回应道别', detail='对方在道晚安，草稿只有客服话术。'))
            return '你也早点休息，晚安。'
        if re.search(r'(?:一直|反复|老是|不停|总在).{0,6}(?:想|琢磨|担心|回忆).{0,18}'
                     r'(?:没(?:说|讲|表达)清|(?:说|答|讲|表达).{0,8}(?:不够好|不好|不对|不清|错|差))', request):
            if _QUIET.search(request) or re.search(r'别问|不想被追问', request):
                trace.append(dict(step='保留说话空间', detail='对方不希望继续被问到细节。'))
                return '嗯，先不问了。我在。'
            trace.append(dict(step='回应懊恼', detail='对方反复琢磨说过的话。草稿只有客套回应，先听具体挂心的那句。'))
            return '你反复想起的是哪句话？咱们一起看看，它有没有说清你当时的意思。'
        longing = re.search(r'(?:^|[，。])我?(?:就是|只是|突然|有点|有些|真的|好|特别|很)*'
                            r'想(?:念)?(家|家人|爸妈|妈妈|爸爸|爷爷|奶奶)(?:了|啦|啊)?[。！…]*$', request)
        if longing:
            trace.append(dict(step='回应想念', detail=f'对方提到想{longing[1]}，草稿只剩寒暄。'))
            return f'想{longing[1]}了啊。你慢慢说，我听着。'
        setback = re.fullmatch(r'我?(好不容易[^，。！？]+)[，,](?:结果|却|偏偏)?([^，。！？]*(?:取消|泡汤|告吹|落空|弄丢|错过)[^，。！？]*)[。！]?', question)
        if setback:
            trace.append(dict(step='回应落空的事', detail=f'草稿只有套话，用户说“{setback[1]}”，又遇到“{setback[2]}”。'))
            return f'{setback[1]}，偏偏{setback[2]}。真扫兴。'
        if GREETING.fullmatch(question):
            trace.append(dict(step='回应招呼', detail='用户只打了招呼，原稿只有客套话。'))
            if re.match('谢谢|多谢', question):
                return '不客气。'
            if re.match('晚安|再见|回头见', question):
                return question.rstrip('。！!~～') + '。'
            return '我在呢。'
        if re.search(r'只想说说|听我说|别劝|不想听建议|别给我建议', question):
            trace.append(dict(step='回应倾诉', detail='对方只想说说，原稿只有客套安慰。'))
            return '嗯，我在听。'
        if re.fullmatch(r'我?(?:今天|现在)?(?:真的|实在|太|好|很|特别)*累(?:了|啊|死了)?[。！…]*', question):
            trace.append(dict(step='回应疲惫', detail='用户说累，原稿只有客套话。'))
            return '累成这样，就先歇会儿吧。想说话了我在。'

    # A blanket reversal carries no identified error. A correction with a
    # concrete replacement belongs to the factual review, not the style edit.
    end = 0
    retract = False
    for body, _ in parts:
        if (_RETRACT.fullmatch(body) or _BLAME.fullmatch(body) or (retract and body == '什么都不懂')
                or (retract and re.fullmatch(r'(?:完全|根本)没有?(?:依据|根据)', body))):
            retract = True
        elif not _APOLOGY.fullmatch(body):
            break
        end += 1
    excess = sum(bool(re.search(r'抱歉|对不起|歉意', body)) for body, _ in parts[:end]) > 1
    # A challenge in the question cannot supply a missing correction in the draft.
    correction = _CORRECTION.search(_QUOTES.sub('', text))
    if not correction and end < len(parts):
        correction = _CORRECTION.search(request)
    if (retract or excess) and correction:
        trace.append(dict(step='保留具体纠正', detail=f'本轮包含“{correction[0]}”，保留更正的内容。'))
        if end < len(parts) and excess:
            trace.append(dict(step='保留更正', detail='保留一句道歉和具体改正，省去重复致歉。'))
            parts = [('抱歉', '，'), *parts[end:]]
            if len(parts) > 2 and _APOLOGY.fullmatch(parts[-1][0]) and '歉意' in parts[-1][0]:
                parts.pop()
        elif end < len(parts):
            parts = [part for i, part in enumerate(parts) if i >= end or not _BLAME.fullmatch(part[0])]
    elif retract:
        trace.append(dict(step='核对改口', detail=f'开头 {end} 处致歉或撤回没有指出具体错处。'))
        parts = parts[end:]
        if not parts:
            return _check_prior(request, history, trace)
        if len(parts) == 1 and re.search(r'例子|举例|示范', request):
            example = re.fullmatch(r'(?:比如|例如)?[你您]?可以先?(?:写|问|说)(?:一句)?“([^“”]+吗)”', parts[0][0])
            if example:
                trace.append(dict(step='整理问句示例', detail='保留原来的问法，把问号放在示例里。'))
                return f'可以这样问：“{example[1]}？”'

    limits = {i for i, (body, _) in enumerate(parts) if _LIMIT.fullmatch(body)}
    if len(limits) == 1:
        trace.append(dict(step='保留限定', detail=f'“{parts[next(iter(limits))][0]}”只出现一次。'))
    if len(limits) >= 2:
        limits.update(i + 1 for i in sorted(limits) if i + 1 < len(parts)
                      and re.fullmatch(r'请[你您]?自行(?:判断|决定)', parts[i + 1][0]))
        reminder = next((body for i, (body, _) in enumerate(parts) if i in limits and '保证' in body), '')
        first = min(limits)
        if first and parts[first - 1][0] in ('请注意', '请注意的是', '需要注意的是'):
            limits.add(first - 1)
        parts = [part for i, part in enumerate(parts) if i not in limits]
        tip = re.search(r'提醒|提示', request)
        if not parts and tip:
            trace.append(dict(step='检查提醒', detail='原稿只有泛泛的声明，没有提到要提醒的事项。'))
            return '你想让我提醒你哪件事？'
        scoped = any(re.search(r'得等|[得要]看|以.+为准|不能作为唯一依据|不能确定|没法确定|还不确定', body)
                     for body, _ in parts)
        advice = tip or any(re.search(r'可以(?:先|多|试)|不妨|建议先', body) for body, _ in parts)
        detail = '保留正文中的具体做法和条件。'
        if not scoped and (reminder or not advice):
            reminder = reminder.removeprefix('也') or '这只能作个参考'
            parts.append((reminder, '。'))
            detail = f'合为“{reminder}”。'
        trace.append(dict(step='合并重复提醒', detail=f'共 {len(limits)} 处泛泛的限定。{detail}'))
    if parts[-1] != original_last and parts[-1][1].rstrip() in ('，', ',', '；', ';', '：', ':'):
        parts[-1] = (parts[-1][0], '。')
    return ''.join(body + sep for body, sep in parts).strip()


def run(case, version):
    context = case.get('context') or {}
    draft = (context.get('draft') or '').strip()
    question = case.get('question', '')
    history = case.get('history') or []
    spirit = context.get('spirit') or '癸癸'
    trace = []
    if draft:
        output, writing = _replay(question, history, draft, spirit, trace)
        if version == 1:
            if writing:
                trace.append(dict(step='保留文本任务', detail='代写、翻译或指定原文里的说话人沿用原稿。'))
            else:
                output = _edit(question, history, output, spirit, trace)
    else:
        trace.append(dict(step='检查输入', detail='未提供草稿，跳过表达检查。'))
        output = ''
    changed = output != draft
    trace.append(dict(step='对照原稿', detail=f'由 {len(draft)} 字改为 {len(output)} 字。' if changed else '文字没有变化。'))
    return dict(actual={'decision': 'revise' if changed else 'keep'}, output=output, trace=trace)
