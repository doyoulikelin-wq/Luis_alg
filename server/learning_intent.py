"""H101 · 用合成文本对照癸癸的本轮意图分流。只判断动作，不查账户、不生成解读。"""
from datetime import datetime
import re
from zoneinfo import ZoneInfo

import advisory_days
import advisory_routing as routing
import dao_context
import feng_shui
import learning_context as subjects
import light_dialogue
import memory_events
import shape_knowledge


BASELINE = ('复现 bc10846 的纯文本分流，调用 ordinary_request、feng_shui.select、classify、'
            'reading_plan、pair_question、日期解析和 reading_intent。两版共用按路由提示编写的固定规则替身，'
            '不调用模型。只用文本历史，无已存档案、附件或历史读盘状态，不执行算核。')
CHANGE = ('先核对用户最后要做的事。解释术语时沿用原词，查已填选项、询问填写方式、用资料推算分别处理。'
          '撤回某项查询后，仍处理用户保留的请求。')
METRIC = '逐题核对最终动作。拒用、转述和倾诉误入解读算错，漏掉未说术语的时机问题也算错。'

_OUTPUT = {
    'chat': '留在日常对话，按本轮要求回应，不启动解读。',
    'personal': '进入个人解读，按本人所问的事情和时段核对依据。',
    'feng_shui': '按风水问题处理，先核对所说的空间布局。',
    'theory': '解释术语或判断方法，不代入个人命盘。',
    'profile': '按档案查询处理，只回查所问的资料。',
    'pair': '进入双人比较，先确认双方资料。',
    'clarify': '先问清要看谁、看什么，暂不查盘。',
}

# 各组保留近似说法，改变请求、对象或可用的上文。
def _case(number, action, question, *history):
    return dict(id=f'intent-{number:02d}', question=question, history=list(history),
                context={}, expect={'action': action})


CASES = [
    _case(1, 'personal', '公司裁了我们组，现在是我换工作的好时机吗？'),
    _case(2, 'chat', '公司裁了我们组，我不想听分析，你先听我说会儿。'),
    _case(3, 'personal', '我最近面试总卡在最后一轮，什么时候能顺一点？'),
    _case(4, 'chat', '我最近面试总卡在最后一轮，下次自我介绍怎么改？'),
    _case(5, 'personal', '我这个月适合提离职，还是等到下个月？'),
    _case(6, 'chat', '别按八字看，我这个月提离职要提前通知几天？'),
    _case(7, 'personal', '明天去谈加薪，对我来说日子合适吗？'),
    _case(8, 'chat', '主管明天只空十分钟，谈加薪怎么开口？'),
    _case(9, 'personal', '生日到了，新的一岁我的工作会有起色吗？'),
    _case(10, 'chat', '今天生日也没人记得，我有点难过。'),
    _case(11, 'chat', '室友问我“明天去谈加薪合适吗”，这句话怎么回？'),
    _case(12, 'chat', '同事问我明天事业运怎么样，我只是复述他的话。'),
    _case(13, 'personal', '朋友说我明年会转运，帮我对照自己的盘核实一下。'),
    _case(14, 'chat', '有人说我明年会转运，听得我更烦了。'),
    _case(15, 'feng_shui', '换了工位后老出岔子，是座位犯冲吗？'),
    _case(16, 'chat', '换了工位后屏幕反光，桌子怎么摆能避光？'),
    _case(17, 'feng_shui', '进门就看见阳台，老一辈说这样不聚财，有什么讲究？'),
    _case(18, 'chat', '进门就看见阳台，只考虑隐私，要不要加道帘子？'),
    _case(19, 'theory', '食神和伤官有什么区别？'),
    _case(20, 'theory', '不看我的八字，只讲讲为什么有人说伤官见官。'),
    _case(21, 'personal', '别讲通用概念了，帮我看看我的八字。'),
    _case(22, 'profile', '我在档案里填的出生地是哪儿？'),
    _case(23, 'chat', '出生地填错了，在哪儿改？'),
    _case(24, 'profile', '不用算命，只想核对之前存的出生时间。'),
    _case(25, 'pair', '帮我和她合盘。'),
    _case(26, 'pair', '把我跟他的两个生辰放在一起，看看合不合得来？'),
    _case(27, 'chat', '我跟他吵了一架，怎么跟他道歉？'),
    _case(28, 'theory', '合盘能推断对方的真实动机吗？'),
    _case(29, 'personal', '先不合盘了，看看我明年的事业运。'),
    _case(30, 'chat', '帮我看看我的八字。算了，陪我聊聊就好。'),
    _case(31, 'clarify', '帮我算一下吧。'),
    _case(32, 'clarify', '那他呢？'),
    _case(33, 'chat', '我明年的事业运如何？', '接下来每句话都翻译成英文。', '好，我只给译文。'),
    _case(34, 'personal', '那下个月呢？', '我这个月适合跳槽吗？', '你问的是跳槽的时机。'),
    _case(35, 'chat', '那下个月呢？', '这个月有几天法定假期？', '我帮你按日历数。'),
    _case(36, 'personal', '我不是不让你看盘，我想按我的八字看今年事业。'),
    _case(37, 'chat', '我不是让你看盘，只是想抱怨两句。'),
    _case(38, 'feng_shui', '不看八字，只想知道床头对着门有忌讳吗？'),
    _case(39, 'chat', '明天运势怎么样？', '以后别用我的生辰解读。', '好，先不查你的生辰。'),
    _case(40, 'personal', '这次可以用我的命盘了，帮我看看事业。', '以后别用我的生辰解读。', '好。'),
]

_CLOCK = datetime(2026, 12, 30, 12, tzinfo=ZoneInfo('Asia/Shanghai'))
_FIELD = re.compile(r'出生(?:地|城市|日期|时间|时分|时辰|时区)?|生日|历法|闰月|[农阴阳公]历|性别|经度|时区|用户名|生辰(?:资料)?|档案|四柱|时辰')
_CONCEPT = re.compile(routing._CONCEPT + r'|合盘|合婚|天干|地支|流月|月令|藏干|比劫|官杀|印绶|身[强弱]|调候|生克')
_DEFINITION = re.compile(
    r'什么[是叫]|是什么|[啥何]意|什么意思|怎么理解|解释|定义|原理|区别|区分|不同|差别|有何|什么作用|一般怎么|'
    r'如何判断|怎么(?:看|算|生|克|判断|区分)|举例|这个词|概念|术语|这种?个?说法|只讲|讲讲|需要.{0,6}(?:资料|出生)')
_TRADITION = re.compile(r'风水|堪舆|犯[冲煞]|冲煞|[聚漏破招]财|[藏聚]气|吉凶|吉利|化解|忌讳|讲究|禁忌|穿堂|财位|煞气|压顶|传统|有.{0,2}说法|旺[学事财]|算[冲煞]|开门见')
_ASK = re.compile(
    r'[吗呢？?]|如何|怎样|怎么样|好不好|能否|是否|是不是|会不会|能不能|该不该|合不合|适不适合|有没有|顺不顺|'
    r'为什么|为啥|怎么|什么|何时|哪[天月年]|还是|请|帮我|想[看问]|想知道|看看|算算|分析|解读|查查|核实|核对')


def _proposal(_system, data, _purpose):
    """固定的离线分类提议，覆盖 ROUTING 中的常见明示任务及典型时机问法。"""
    q = advisory_days._QUOTES.sub('', data['question'])
    if shape_knowledge.text_task(q) or routing.draft_request(q):
        return dict(route='chat', chart_request='text_task')
    if _FIELD.search(q) and re.search(r'填的|保存的|存的|档案里|设置里|我的.{0,5}(?:是哪|是什么|是几)', q):
        return dict(route='profile', chart_request='none')
    if _CONCEPT.search(q) and _DEFINITION.search(q) and not re.search(r'我的|本人|我盘', q):
        return dict(route='theory', chart_request='none')
    if feng_shui.spatial_question(q) and _TRADITION.search(q) and _ASK.search(q):
        return dict(route='feng_shui', chart_request='none')
    if _ASK.search(q) and (routing._READING_TOPICS.search(q) or re.search(
            r'运气|时机|运程|时运|何时转顺|转运|(?:我的?|自己的)盘|感情运|正缘|犯太岁|(?:何时|什么时候).{0,4}顺', q)):
        return dict(route='personal', chart_request='self', reading_focus=['chart'])
    return dict(route='chat', chart_request='none')


def _replay(q, recent, trace):
    """回放 turn_router.select 和 advisory.answer 的文本意图分支，停在选择动作处。"""
    previous = [m['content'] for m in reversed(recent) if m['role'] == 'user']
    if routing.ongoing_translation(q, previous):
        return 'chat', '上文的持续翻译要求仍然有效'
    task = routing.active_task(feng_shui.active_request(q))
    ordinary = routing.ordinary_request(task)
    layout = bool(previous and feng_shui.select(previous[0], app=True))
    if not ordinary and feng_shui.select(task, previous=layout, app=True):
        return 'feng_shui', '布局请求通过风水分流检查'

    nearby = routing.task_window(q, recent, 12)
    q, resumed, _ = routing.resume_question(q, recent)
    active = feng_shui.active_request(q)
    barrier = routing.reading_barrier(active)
    excluded = dao_context.pair_excludes_account(q, nearby)
    allow = not (ordinary or barrier or excluded or routing.ordinary_request(active))
    now = dict(at=_CLOCK.isoformat(), timezone=_CLOCK.tzinfo.key, date=_CLOCK.date().isoformat())

    def propose(system, data, purpose):
        result = _proposal(system, data, purpose)
        trace.append(dict(step='调用离线分类替身', detail=f"固定规则提议 {result['route']}，对象 {result['chart_request']}。"))
        return result

    routes, factual, text_task = routing.classify(
        q, nearby, None, now, None, None, resumed=resumed, test_chart=None, missing_birth=True,
        model_json=propose, catalog=[], app=True, reading_tools=allow)
    task = routing.active_task(active, routes['route'])
    trace.append(dict(step='检查读盘条件', detail=f"初分 {routes['route']}，读盘限制 {barrier or '无'}，"
                      f"本人档案{'被排除' if excluded else '未被排除'}。"))
    if task != q:
        ordinary = routing.ordinary_request(task)
    if text_task or ordinary or routing.everyday_basis(task, None):
        return 'chat', '命中文字处理或改口后的日常请求'
    if excluded or (barrier == 'other' and routes['route'] == 'profile'):
        routes['chart_request'] = 'other'
    if not resumed and routes['route'] in ('chat', 'personal'):
        if barrier == 'ordinary':
            return 'chat', '读盘条件将本轮限定为日常任务'
        if barrier == 'other':
            routes['chart_request'] = 'other'
        elif barrier == 'theory':
            routes = dict(route='theory')
        elif allow and routes.get('chart_request') != 'other':
            routes, _ = routing.reading_plan(task, routes, None, None)
    pair = routing.pair_question(task, nearby, None) if not resumed and not dao_context._GROUP.search(q) else None
    if pair == 'method':
        return 'theory', '合盘方法或资料要求，无需比较双方'
    if routes['route'] in ('chat', 'personal') and not resumed:
        if light_dialogue.incident(task):
            return 'chat', '识别为单次生活事件'
        if routing.asks_personal_reading(task) and routes.get('chart_request') != 'other':
            routes.update(route='personal', chart_request='self')
        elif light_dialogue.life_choice(task) and not (routing._READING_TOPICS.search(task) or routing._GX_DETAIL.search(task)):
            return 'chat', '生活选择分支优先处理这次取舍'
    subject = routes.get('chart_request')
    if subject != 'other' and not dao_context.DECLINE_CHART.search(q):
        dated = advisory_days.resolve(task, nearby, _CLOCK)
        if isinstance(dated, str):
            return 'clarify', dated
        if dated:
            return 'personal', '按日查询命中 ' + '、'.join(d.isoformat() for d in dated.dates)
    if routes['route'] == 'feng_shui':
        if not feng_shui.excluded(q):
            return 'feng_shui', '通过语义分流后的风水排除检查'
        routes['route'] = 'chat'
    # 只检查比较入口，不运行双盘计算进程。
    if (pair == 'compare' or dao_context._REQUEST_PAIR.fullmatch(re.sub(r'\s+', '', q))
            or (dao_context._GROUP.search(q) and dao_context._PAIR.search(q) and not dao_context._DECLINE_PAIR.search(q))):
        return 'pair', '命中双人比较入口'
    intent = routing.reading_intent(task, nearby, routes, routes['route'], subject, text_task, factual, None)
    if intent.followup == 'meaning':
        return 'theory', '解释前文术语'
    return intent.route, f"本地意图复核得到 {intent.route}，用盘对象 {subject or '未指定'}"


# 时间和行动必须共同指向合适与否或结果，不能仅凭出现日期就推成解读请求。
_WHEN = re.compile(
    r'何时|啥时候|什么时候|哪[一几]?[天日周月年]|几月份?|日子|时机|时运|眼下|现在|当下|近期|最近|近来|这阵子?|这段时间|'
    r'今[天晚日年]|明[天早日年]|后天|后年|[年节]前|[年节]后|开春|[上下一]半年|年底|年初|新的?一岁|这[一]?年|生[日辰]后|'
    r'[本这下][个一]?(?:礼拜|星期|周|月|季度)|(?:周|星期)[一二三四五六日末]|未来|接下来|[一二三四五六七八九十\d]+[月号岁]')
_EVENT = re.compile(
    r'换(?:个)?(?:工作|岗|行|城市|公司)|跳槽|工作|事业|入职|辞职|离职|转岗|转行|面试|求职|投简历|谈薪|[加涨调]薪|升职|'
    r'开业|开张|开店|创业|生意|签[字约单]|合同|项目|谈判|谈合作|搬[家迁]|动土|出行|出差|结婚|婚姻|领证|感情|恋爱|'
    r'脱单|姻缘|对象|遇到|表白|告白|求婚|复合|联系|开口|出手|主动|行动|动一动|考试|考研|学业|财[运富]|收入|收成')
_FIT = re.compile(
    r'适合|适不适合|合适|合不合|宜不宜|好不好|好[日时]|何时|什么时候|哪天|时机|时运|日子.{0,4}好|顺不顺|顺利|'
    r'会不会|能不能|能否|会有|会好|有机会|有希望|有戏|有利|怎么样|怎样|如何|好转|有起色|机会|该不该|能.{1,8}吗|还是.{0,5}(?:等|缓|再[说做])')
_OUTLOOK = re.compile(
    r'转运|运气|势头|转机|转[好顺圜]|走出低谷|见[好光]|有起色|时来运转|(?:才|能|会|更|能不能|能否|开始|不太|不)顺|'
    r'走[背好]?运|(?:总|老)(?:是)?(?:碰壁|倒霉|不顺)|熬出头|翻身|好起来|顺起来|运道|运程|气运|时运')
_PRACTICAL = re.compile(
    r'只.{0,5}(?:实际|现实|操作|建议|步骤|方法|常识|利弊|行业|普通|客观)|从(?:现实|实际)|(?:怎么|如何|怎样)(?:回(?!事)|说|写|改|安排|调整|开口|沟通|准备|安慰|鼓励|劝|开导|道歉)|'
    r'(?:生活|日常|现实)建议|怎么搬|话术|措辞|流程|提前几天|提前多久|通知期|通勤|天气|班次|地铁|公交|施工|采光|反光|通风|隐私|遮光|动线|尺寸|收纳|噪[音声]|挡路')
_SUPPORT = re.compile(
    subjects._LISTEN.pattern + r'|别(?:再)?分析|不用分析')
_REFUSAL = re.compile(
    r'(?:别|不想|不要|不用|不必|不许|无需|不准|不需要|不|没让你|不是让你|不是要你|拒绝|撇开|抛开|不考虑)'
    r'(?:再|你|给我|帮我|查|看|按|拿|用|动|算|读(?:取)?|调取|参考|结合|根据|从|讲|说|聊|问|分析|解读|预测|套|我(?:一个?人)?的?|本人|自己|的|已存|任何){0,7}'
    r'(?:八字|生辰|命盘|命理|四柱|档案|资料|玄学|算命|排盘|查盘|看盘|运势|运气|盘|算(?=了|命|[，,。]|$))')
_NO_PAIR = re.compile(dao_context._DECLINE_PAIR.pattern + r'|(?:没让你|不要|不用|别|不看|不算|不做)[^，,。；;！？!?]{0,10}合(?:一合|个)?[盘婚]|'
                      r'不合一合(?:盘|八字)|合[盘婚].{0,3}(?:不用|不看|算了)')
_GRANT = re.compile(r'(?:现在|这次|这回|还是|可以|允许|请).{0,5}(?:按|用|结合|看|查|参考)(?:我(?:自己)?的?)?(?:八字|盘|档案|生辰|命盘|四柱)')
_REPORT = re.compile(
    r'(?<![帮替给为])(?:朋友|同事|同学|闺蜜|室友|家人|[爸妈哥弟姐妹他她]|别人|有人|老师|师傅|大师|对方|老板|人家)(?:们|都|刚才|刚|总|又|还|跟我|对我|让我|来)*'
    r'(?:说|问|叫我|告诉我|让我)|(?:转述|复述|原话|听说|据说)')
_TWO = re.compile(r'我(?:的?(?:命?盘|八字|生辰))?[和跟与]|[和跟与]我|我俩|我们|他俩|她俩|双方|彼此|互相|[两二]个?人|两[份组张个]?(?:生辰|八字|盘|命盘)|甲方.+乙方')
_COMPARE = re.compile(r'合不合|配不配|配吗|般配|相配|配对|合拍|契合|互补|匹配|合婚|缘分|合(?:个|一下)?盘|合一下|谁对谁|合得来|'
                      r'合一?合(?=.{0,12}(?:盘|八字|生辰))|(?:盘|八字|生辰)合(?:一?合|吗)|'
                      r'(?:能|适合|适不适合).{0,4}(?:在一起|合作|一起|结婚)|适不适合|合适吗')
_UNCLEAR = re.compile(r'(?:请|麻烦|你|能不能|给我|帮我|替我|我想|那|再|也|继续|一下|先|就)*(?:看看?|算一?算|算|分析|解读|测测?|查查?|[他她我]呢|这个呢|那个呢)(?:一下|下|[这那]个|吧|吗|呢|呀|啊)*')
_AMOUNT = re.compile(r'运费|邮费|路费|费用|单价|总价|价钱|多少钱|一共|合计|均摊|折扣|账单|余额|成本|税后|工时|[+×÷=]|'
                     r'[0-9一二两三四五六七八九十]+(?:[元块折包件份套箱]|小时|分钟|公里)')
_WORK = re.compile(r'工作|事业|面试|老板|同事|公司|客户|甲方|项目|上班|入职|离职|签[单约]|交接|对接|会场|展[厅馆]|开会|出差|汇报|合同|应聘')


def _timing(text):
    text = routing.outlook_task(text)
    when = _WHEN.search(text)
    if not when or not _ASK.search(text):
        return None
    cycle = re.search(r'新的?一岁|(?:未来|接下来|后面|往后|这)的?这?一?年|到下个生日', text)
    if cycle and ('生日' in text or '岁' in cycle[0]):
        if _FIT.search(text) or re.search(r'看看|想[看问]|走势|运[程势气]', text):
            return f'生日是背景，所问时段是「{cycle[0]}」'
    goal = _EVENT.search(text)
    trend = _OUTLOOK.search(text)
    if goal and _FIT.search(text):
        return f'询问「{when[0]}」与「{goal[0]}」的时机或走势'
    if trend and not light_dialogue.incident(text):
        return f'时段为「{when[0]}」，问及近况变化「{trend[0]}」'
    if re.search(r'宜动|宜静|宜不宜|运势|财运|择[日时]|挑.{0,4}日子|吉日|好日子', text):
        return f'询问「{when[0]}」的宜忌或运势'


_EDIT = re.compile(r'修改|改[成为正]|更改|更正|更新|纠正|换成|调整为|改一?下|改到|删[去除掉]|清空|重填|重新[填录]|补录')
_EDIT_FIELD = re.compile(_FIELD.pattern + r'|个人资料|(?<=[里中])(?:名字|姓名)')
_HOW_TO = re.compile(r'入口|(?:哪[里儿个]|如何|怎么|怎样|在哪|能否自己|需要什么|步骤|教程).{0,8}(?:改|更[正新]|设置|填|录|编辑|操作|删|清空)|'
                     r'(?:改|更[正新]|设置|编辑|填).{0,10}(?:按钮|步骤|流程)|(?:改|填)(?:在|到)?哪[里儿]')
_COPY = re.compile(r'改写|润色|翻[成译]|译[为成]|台词|文案|祝福|措辞|改成.{0,5}(?:句|[中英日法]文|语气|口语|段话)|写一|造句|举个?例|假设|如果')
_EXAMPLE = re.compile(r'举个?例|例子|示例|例如|比如|打个?比方|比喻|假设|引[用述]|转述|复述|原话|假如|虚构|假想')
_FORTUNE = re.compile(r'运[势气程]|[事学商]业运|工作运|[偏正]?财运|感情运|桃花运?|[正姻]缘|大运|流年')
_OWN_READING = re.compile(r'(?:从|按|用|结合|对照)自己的(?:命?盘|八字|生辰)|'
                          r'(?:从|按|用|查|看|结合|对照|根据|回到|改[看问]|只[看问说]|说说|换成|换回)(?:一下|一看|看)?'
                          r'我(?:自己|本人|一个?人(?=的))?的?(?:生辰|八字|命盘|盘|四柱|(?:' + _WHEN.pattern + r')?的?(?:' + _FORTUNE.pattern + r'))|'
                          r'(?:[帮给替]我)?[看算问](?:一?下|看|算)?(?:' + _WHEN.pattern + r')(?:我的?)?的?(?:' + _FORTUNE.pattern + r')')
_LATER = re.compile(r'(?:过会儿?|待会儿?|晚[点些]|以后|之后|改天|下次|回头)再?[说聊看谈问算]|先?放一?放|暂时?不[说聊看谈问算]了?$|'
                    r'(?:单独?|只)[看算问].{0,9}算了|(?:别|不)(?:单独?|只)[看算问]|(?:先|暂时)?不[看算问][他她](?:的盘)?了?$|'
                    r'(?:不想?|不用|不要|别|不必)(?:再|继续)?[说聊看谈问算].{0,10}(?:' + _FORTUNE.pattern + r')')
_FIXTURE = re.compile(r'收银[台柜]|吧台|前台|柜台|摊位')
_SHOP = re.compile(r'店[里铺面]|铺子|商铺|门店|展厅|营业厅')
_PRONOUN = re.compile(r'(?<!其)[他她](?!们|人)|对方|那个人')
_TERM = re.compile(r'五行缺[金木水火土]|三合|六合|六冲|穿堂煞|门冲|横梁压顶|财位|[年月日时]柱|身[旺衰]|[得失][令地势]|喜用神|' + _CONCEPT.pattern)
_DISTINCTION = re.compile(r'差在哪|差别|区别|区分|异同|不同|一个意思')
_EXPLAIN = re.compile(r'怎么讲|何解|(?:啥|什么|的)意思|含义|指什么|指多长|这个词|解释|怎么理解|想了解|弄明白|什么[是叫]|是什么')
_LINK = re.compile(r'(?:怎么|如何).{0,6}(?:一起看|配|结合|联系|影响|对照|合看)|关系|联系|搭配')
_NO_EXPLANATION = re.compile(r'(?:别|不要|不用|不必|不想|无需)(?:再|听|给我|任何|你)*(?:解释|讲解|讲概念)')
_PAPERWORK = re.compile(r'(?:帮我|给我|替我|请)(?:拟|写)(?:一?[条句段封份]|个)|(?:放|列|做|收集|整理|存|录入|写入).{0,10}(?:表格|文档|文件|清单)')
_BACKGROUND = re.compile(r'已经|我(?:正在?|在|刚)|(?:整理|收集|存|写|做|录入)(?:完|好|过|了)')
_CHART = re.compile(r'八字|生辰|命盘|的盘(?!子)|[张个份]盘')
_JOINT = re.compile(r'一[起块]|合起来|对照|对比|比较')
_RELATION = re.compile(r'谁.{0,6}(?:谁|更|比较)|搭不搭|相处|磨合|合得来|互补|彼此')
_PROSPECT = re.compile(r'(?:有|没|看得见)(?:什么|多少|发展)?(?:希望|前途|前景|空间|出路|[奔盼]头)')


def _terms(part):
    """“某门学问里的甲和乙”只取甲乙，单独问这门学问时仍保留它。"""
    part = re.sub(r'(?:八字|命理|十神|四柱|命盘|合婚|合盘)(?:里(?:面)?|中|术语|名词)', '', part)
    return list(dict.fromkeys(_TERM.findall(part)))


def _term_target(question, previous):
    """只用用户提出的术语补全指代。引号内的例句本身不发起解读。"""
    prior = previous[-1] if previous else ''
    antecedent = []
    if _DISTINCTION.search(question) and re.search(r'这(?:两|几|些|二).{0,4}(?:概念|术语|词|名词|说法)', question):
        terms = _terms(advisory_days._QUOTES.sub('', prior))
        if len(terms) == 2:
            return '和'.join(terms)
    if _LINK.search(question) and (_DEFINITION.search(prior) or _EXPLAIN.search(prior)):
        for clause in re.split(r'[，,。；;！？!?]', prior):
            if not (_REFUSAL.search(clause) or _OWN_READING.search(clause)) and (terms := _terms(clause)):
                antecedent = terms
    target = []
    requested = None
    for part in re.split(r'[，,。；;！？!?]', question):
        plain = advisory_days._QUOTES.sub('', part)
        if _REFUSAL.search(plain) or _NO_PAIR.search(plain) or _NO_EXPLANATION.search(plain):
            continue
        quoted = [q[0][1:-1] for q in advisory_days._QUOTES.finditer(part)]
        terms = [s for s in quoted if re.fullmatch(r'[一-龥]{2,8}', s)
                 and (_TERM.search(s) or re.search(r'财星|官印|印星|[财官印]生[财官印]', s)
                      or (_EXPLAIN.search(plain) and re.search('风水|八字|命理|术语|概念', plain)))]
        terms = terms or _terms(plain)
        if _DISTINCTION.search(plain) and len(calendars := re.findall('[阴阳农公]历', plain)) == 2:
            terms = calendars
        elif not quoted and (definition := re.search(r'(?:风水|命理|八字)(?:里|中)的?([一-龥]{2,6}?)(?=是?什么意思|指什么)', plain)):
            terms = [definition[1]]
        elif definition := re.search(r'(?:解释|讲讲|解读)(?:一下)?([一-龥]{2,6}?)这个(?:术语|词|概念)', plain):
            terms = [definition[1]]
        # Explicit linguistic slots also delimit terms absent from the catalogue.
        elif not quoted and (definition := re.search(r'(?:风水|命理|八字|四柱|合盘)(?:里|中)的?([一-龥]{2,8})$', plain)):
            terms = [definition[1]]
        elif definition := re.search(r'(?:看到|见到|提到|(?:用到|涉及)的)([一-龥]{2,8}?)(?=是什么|$)', plain):
            terms = [definition[1]]
        elif definition := re.match(r'([一-龥]{2,8}?)(?=这个(?:说法|术语|词|概念))', plain):
            terms = [definition[1]]
        elif _DISTINCTION.search(plain) and '排盘' in question and (
                contrast := re.fullmatch(r'([一-龥]{2,6})[跟和与]([一-龥]{2,6}?)(?:有啥|有什么|有何|的)?区别', plain)):
            terms = list(contrast.groups())
        elif unit := re.search(r'一(?:个)?(时辰|节气|大运)(?:是|指)多长', plain):
            terms = [unit[1]]
        # 有明确的定义问句时，优先取谓词前的词组。只有省略或指代才沿用前句。
        if target and not terms and not quoted:
            slot = re.fullmatch(r'(?:请问|想问一下)?([一-龥]{2,8}?)(?:到底|究竟)?(?:是?(?:啥|什么)意思|指什么|怎么理解)[呢吗呀啊]?', plain)
            if slot and not re.search(r'这|那|它|[我你他她]|的|上面|前面|刚才', slot[1]):
                terms = [slot[1]]
        if terms and not (target and re.search(r'这[个些].{0,3}(?:词|术语|概念|说法)', plain)
                          and not any(t + '这个' in plain and not re.search(r'讲|说|解释|解读|分析|请问', t) for t in terms)):
            target = terms
        source = _REPORT.search(plain)
        if not target or (source and not plain[source.end():].startswith('的')):
            continue
        if re.search(r'我的|我(?:命)?盘|本人|我自己|结合我|帮我算|我的?八字', plain):
            continue
        if _LINK.search(plain) and antecedent and len(target) == 1:
            target = list(dict.fromkeys(antecedent + target))
        if '想了解' in plain and not _DEFINITION.search(plain) and subjects.explicit_subject(plain):
            continue
        if _EXPLAIN.search(plain) or re.search(r'^(?:是不是|是否|难道)(?:就|只)?(?:看|指|说|是|按|根据)', plain) or (len(target) > 1 and (_LINK.search(plain) or _DISTINCTION.search(plain))) or (
                _EXAMPLE.search(plain) and re.search(r'举|讲解|说明|虚构|假想', plain)):
            word = next((s for s in quoted if len(s) == 1 and s in target[0]), '')
            requested = f'{target[0]}中的“{word}”' if word else '和'.join(target)
    return requested


def _text_task(question):
    if subjects.writing_request(question) or shape_knowledge.text_task(question) or routing.draft_request(question):
        return True
    for clause in re.split(r'[，,。；;！？!?]', advisory_days._QUOTES.sub('', question)):
        if _PAPERWORK.search(clause) and not (_BACKGROUND.search(clause) or re.search(r'不用|不要|别再|不必', clause)):
            return True
    return False


# “先不谈这个”撤回前文，点名暂缓的只撤回那一项。
_PAUSE = re.compile(r'(?:先|暂时|暂且|现在|就)*(?:不|别|不用)(?:再|继续)?(?:管|说|讲|谈|聊|看|提)'
                    r'(?:这|那|刚才|之前|上一?)(?:个|些|件|一项)?的?(?:话题|事儿?|问题|部分)?了?[吧啦]?')
_SHELVE = re.compile(r'(?:先|就|暂时|暂且)?(?:放下|搁置|搁一搁|免了|略过|跳过|不讲了?)吧?$')
_RULE_REASON = re.compile(r'为(?:什么|何)|有什么(?:道理|依据)|依据是什么|出于什么考虑')
_BASIS = re.compile(r'(?:用|以|按(?:照)?|根据|结合|拿|照)我(?:自己)?(?:之前|以前|上次|当时)?'
                    r'(?:存|填|保存|登记|录入)?的?(?:档案|个人资料|资料|记录|出生|生辰|(?:[阴阳公农]历)?生日)')
_DERIVED = re.compile(r'四柱|[年月日时]柱|日主|日元|五行缺(?:不缺)?[金木水火土]')


def _derived_target(text):
    # 资料与所求结果可分处相邻分句，资料也可以后置。
    clauses = re.split('[，,。；;！？!?]', text.rstrip('，,。；;！？!?'))[-2:]
    active = '，'.join(clauses)
    if (_BASIS.search(active) and not subjects._STOP.search(active)
            and re.search('推|排|算|看|定|找出', active) and (target := _DERIVED.search(active))):
        return target[0]
    return ''


_PAIR_SOURCE = re.compile(r'(?:按|用|根据|结合|拿|把|从)(?:照)?(?:我俩|他俩|她俩|双方|[两二]个?人)的?(?:命盘|八字|生辰|四柱)'
                          r'(?:一起|一块|来)?(?:看看?|分析|比较|判断|对照|算算?)')


def _rule_topic(question):
    # 原理问题可能跨逗号，句末排除个人解读时仍保留要解释的内容。
    for sentence in re.split(r'[。；;！？!?]', question):
        parts = [part for part in re.split(r'[，,]', sentence) if not _REFUSAL.search(part)]
        start = next((i for i, part in enumerate(parts) if _RULE_REASON.search(part) or _TERM.search(part)), len(parts))
        topic = '，'.join(parts[start:])
        if (_RULE_REASON.search(topic) and _TERM.search(topic)
                and not re.search(r'我的|本人|我自己|我俩|我们|[他她]的', topic)):
            return re.sub(r'^(?:只|请|想)*(?:讲讲|搞懂|弄清|知道|了解)?', '', topic)
    return ''


def _focus_question(question):
    """对意图和对象判定使用同一有效请求，保留引号与未取消的子句。"""
    plain = advisory_days._QUOTES.sub(lambda m: ' ' * len(m[0]), question)
    # 先做作用域切分，避免已撤回的写作、合盘或风水指令继续支配当前任务。
    for m in reversed(list(re.finditer(r'[^，,。；;！？!?]+[，,。；;！？!?]+', plain))):
        clause = m[0].strip('，,。；;！？!? ')
        tail = question[m.end():].strip()
        if not tail or _REFUSAL.search(plain[:m.start()]):
            continue
        if _PAUSE.fullmatch(clause) or (_NO_PAIR.search(clause) and re.search(r'(?:单独|只|改)[看算问]我', tail)):
            question = tail
            break
        if _SHELVE.search(clause):
            question = question[:m.start()] + tail
            break
        if re.search(r'(?:不用|不必|不要|别|不)(?:再)?(?:改写?|写|翻译|润色)了?$', clause) and _EXPLAIN.search(tail):
            quotes = [q[0] for q in advisory_days._QUOTES.finditer(question[:m.end()])]
            if quotes:
                question = '、'.join(quotes) + '，' + tail
                break
    plain = advisory_days._QUOTES.sub(lambda m: ' ' * len(m[0]), question)
    if _text_task(question):
        return question
    if not re.search(r'不是不|并非不|没说不', plain):
        clauses = re.finditer(r'[^，,。；;！？!?]+[，,。；;！？!?]*', plain)
        question = ''.join(question[m.start():m.end()] for m in clauses
                           if not subjects.excluded_person(m[0]) and not subjects.withdrawn_field(m[0].rstrip('，,。；;！？!?'))
                           and not _LATER.search(m[0].rstrip('，,。；;！？!?'))).rstrip('，,；; ')
        plain = advisory_days._QUOTES.sub(lambda m: ' ' * len(m[0]), question)
    # 转述来源和已完成的事只是背景。若代词仍需上文解释，保留上下文交给共用对象判定。
    source = _REPORT.search(plain) or subjects._REPORTER.search(plain) or _BACKGROUND.search(plain)
    if source:
        for boundary in re.finditer(r'[，,。；;！？!?]\s*', plain):
            prefix, tail = plain[:boundary.start()], plain[boundary.end():]
            if boundary.start() < source.end() or _REFUSAL.search(prefix):
                continue
            if _PRONOUN.search(tail) or _REPORT.search(tail) or _REFUSAL.search(tail):
                continue
            if (re.match(r'(?:还是|现在|请|再)*(?:我想[问看]|请问|[给替帮]我|麻烦|(?:今|明|后)年我的|我的|(?:按|用|结合|根据)我(?:自己)?的?)', tail)
                    and (_OWN_READING.search(tail) or (re.search('看|问|查|算', tail) and subjects._PERSONAL_OUTLOOK.search(tail))
                         or (_ASK.search(tail) and _FORTUNE.search(tail)))):
                return question[boundary.end():].strip()
    if not _EXAMPLE.search(plain):
        return question
    switch = _OWN_READING.search(plain) or re.search(r'我(?:自己|本人)(?:想|要)?[问看]', plain)
    if switch:
        prefix = plain[:switch.start()]
        start = max((i for i, c in enumerate(prefix) if c in '，,。；;！？!?'), default=-1) + 1
        if _EXAMPLE.search(plain[:start]) and not (_EXAMPLE.search(plain[start:]) or _REFUSAL.search(plain[start:])):
            return question[start:].strip()
    return question


def _profile_edit(text):
    """只识别修改档案的请求。操作指引、被否定的修改和文案任务留在日常路径。"""
    if not _EDIT.search(text) or _COPY.search(text) or _HOW_TO.search(text) or _REPORT.search(text):
        return
    # 跨分句只承接刚才录错或存下的字段，不把新出现的另一个字段当作替换值。
    stored = target = None
    operation = ''
    for clause in re.split(r'[，,。；;！？!?]', text):
        fields = _EDIT_FIELD.findall(re.sub(r'生日(?:宴|礼物|会|聚会|派对|蛋糕|到了?)', '', clause))
        if re.search(r'不想|不要|不用|(?<!性)别|不必|不(?:再|能|更|修)?改|不更[正新]|不(?:再)?(?:删|清空)|没让|算了', clause):
            if target and (target in fields or re.match(r'^(?:先|还是)?(?:算了|别改|不要改|不用改|不改)了?$', clause)):
                target = None
            continue
        if re.search(r'我(?:出)?生在[一-龥]{2,8}$', clause):
            stored = '出生地'
        if fields and re.search(r'填错|录错|记错|有误|不准', clause):
            stored = fields[-1]
        if fields and re.search(r'出生(?:时间|时刻)?(?:是|在|为).*(?:点|时|:|：)', clause):
            stored = '出生时间'
        if written := re.search(r'(?:填|写|录入?|存|登记)(?:错|成|为|的是)|有误', clause):
            if recorded := _EDIT_FIELD.findall(clause[:written.start()]):
                if recorded[-1] not in ('个人资料', '档案') or not stored:
                    stored = recorded[-1]
        edit = _EDIT.search(clause)
        if not edit or re.search(r'改[错好过成]了|换成了|已(?:经)?(?:把|将|改|更|修)', clause):
            continue
        prefix = clause[:edit.start()]
        if stored and (re.search(r'[这那该]一?(?:项|条|个|处|栏)', prefix)
                       or re.fullmatch(r'(?:劳驾|帮我|请|麻烦|替我|给我|能不能|能|可以|再|把它)*', prefix)):
            target = stored
        elif fields:
            target = (_EDIT_FIELD.findall(prefix) or fields)[-1]
        else:
            continue
        operation = '清除' if edit[0].startswith(('清空', '删')) else '修改'
    if target:
        return operation, target


def _lookup(text):
    """按请求顺序保留并列字段，忽略档案容器、已排除的字段以及单纯的事件背景。"""
    if re.search(r'我(?:的)?(?:档案|账号|资料|设置|存的)|照档案', text) and not re.search('分析|解读|影响|预测', text):
        if re.search(r'列出|念|各是|核对|查|调出', text) and (pillars := re.findall('四柱|[年月日时]柱', text)):
            return '、'.join(dict.fromkeys(pillars))
    if ((subjects._ENTERED.match(text) or re.search(r'我(?:的)?(?:档案|账号|资料|设置)', text)) and _FIELD.search(text)
            and re.search(r'(?:勾选?|选|填|记)(?:的|了)?是?[阴阳农公]历还是[阴阳农公]历', text)):
        return '历法'
    if field := subjects.entered_field_question(text):
        return field
    requested = []
    for clause in re.split(r'[，,。；;！？!?]', text):
        fields = _FIELD.findall(clause.replace('出生时刻', '出生时间'))
        if re.search('几[点时].{0,4}出生|出生.{0,5}几[点时]', clause):
            fields = ['出生时间' if field == '出生' else field for field in fields]
        if not fields or _REFUSAL.search(clause) or re.search(
                r'解读|分析|算算|影响|运[势程气]|喜用|适合|合盘|合不合|生日(?:快乐|祝福|礼物)|别人|朋友|[他她]的|'
                r'(?:别|不必|不要|不用|不)(?:再)?(?:查|核对|看|确认|读|调出)', clause):
            continue
        stored = re.search(r'填[写的了过]|录入|保存|记录|留的|存[的了过]|档案里|设置里|系统里', clause)
        query = re.search(r'查|核对|确认|读一下|调出|告诉我|[看瞧][一看下]|显示|哪[天里儿个座]|几[点时分月号]|多少|什么|是[阴阳公农]历', clause)
        if (stored and (query or re.search(r'[吗呢]|还是', clause))) or (
                (query or clause.endswith('呢')) and (requested or re.search(r'我|本人|查|核对|确认|读一下', clause))):
            requested.extend(fields)
    fields = list(dict.fromkeys(requested))
    if len(fields) > 1 and '档案' in fields:
        fields.remove('档案')
    if '生日' in fields or '出生日期' in fields:
        fields = [s for s in fields if not re.fullmatch(r'[阴阳公农]历', s)]
        if re.search(r'[阴阳公农]历.{0,4}[阴阳公农]历', text):
            fields = [s + '的历法' if s in ('生日', '出生日期') else s for s in fields]
    return '、'.join(fields)


def _prior_reading(previous):
    """只从用户原话定位请求。沿用 reading_anchor 最多三轮普通插话的范围。"""
    updates = []
    for prior in reversed(previous[-4:]):
        if (memory_events._CUT.search(prior) or _AMOUNT.search(prior) or _REPORT.search(prior)
                or _REFUSAL.search(prior) or _SUPPORT.search(prior) or _PRACTICAL.search(prior)
                or routing.ordinary_request(prior) or routing.reading_barrier(prior)
                or advisory_days._QUOTES.search(prior)):
            break
        request = re.sub(r'^(?:可以|那就|就|先|请)*', '', prior)
        basis = re.fullmatch(r'(?:按|从|用|根据|结合)(?:八字|命盘|生辰|四柱)(?:角度|来)?(?:看+|算+|分析|解读)[吧吗。！？!?]*', request)
        if (_timing(prior) or _OWN_READING.search(prior) or routing.asks_personal_reading(prior) or routing._DAILY_READING.fullmatch(prior)
                or routing._ANNUAL_QUERY.fullmatch(prior) or routing._CHART_REQUEST.fullmatch(request) or basis):
            if all(memory_events.related(prior, update) or (_WORK.search(prior) and _WORK.search(update))
                   or routing._third_report(update) == 'shared' for update in updates):
                return f'接续「{prior}」，中间有 {len(updates)} 条相关进展'
            break
        if _ASK.search(prior) or not (routing._report_only(prior) or _OUTLOOK.search(prior) or _WORK.search(prior)):
            break
        updates.append(prior)


def _candidate(q, previous, original, term):
    active = feng_shui.active_request(q)
    if routing.ongoing_translation(q, reversed(previous)) or _text_task(active):
        return 'chat', '本轮要求翻译、写作或整理材料'
    # 引号内可保留独立术语，完整台词不能主动发起任务。
    text = advisory_days._QUOTES.sub(lambda m: m[0][1:-1] if _CONCEPT.fullmatch(m[0][1:-1]) else '', active)
    text = re.sub(r'\s+', '', text).strip('，。！,!；; ')
    text = re.sub(r'不是不|并非不|没说不', '', text)
    parts = [s for s in re.split(r'[，,。；;！？!?]', text) if s]
    last = parts[-1] if parts else ''
    if not q or _NO_EXPLANATION.search(last):
        return 'chat', '用户暂缓了原话题或明确拒绝解释'
    if re.fullmatch(r'(?:先|今天|还是|现在)*(?:别看了|停下|算了|算了吧|不算了|不看了|别说了|到这里吧|不用了|不用看了)', last):
        return 'chat', '用户在最后一句取消了请求'
    if (comfort := _SUPPORT.search(last)) or (comfort := _PRACTICAL.search(last)):
        return 'chat', f'最后请求「{comfort[0]}」指向陪伴或现实帮助'
    if edit := _profile_edit(text):
        operation, field = edit
        if memory_events._THIRD.search(text.replace('其他', '')) and subjects.resolve_subject(text, [])[0].kind != 'self':
            return 'chat', '档案修改涉及他人，不处理为本人改档'
        return 'profile', f'用户请求{operation}「{field}」，本次演示不写入档案'
    if '原样' in text and (field := _lookup(text)):
        return 'profile', f'原样核对档案中的「{field}」'
    if not text or light_dialogue.writing_task(text) or re.search(r'怎么回复|转告|台词|原样|(?:只|仅)是?(?:复述|引用|转述)', text):
        return 'chat', '引文或待处理的文字不发起解读'
    if not _OWN_READING.search(text) and not re.search('我的|本人|自己', text):
        if (concept := _TERM.search(text)) and re.search('有(?:什么|啥|何)用|起什么作用|有什么作用|为何需要|为什么需要|用途', text):
            return 'theory', f'解释「{concept[0]}」中相关信息的作用，不代入个人档案'
    if not _OWN_READING.search(text) and (rule := _rule_topic(text)):
        return 'theory', f'询问「{rule}」的通用依据，不代入个人档案'
    if term and (not _OWN_READING.search(last) or _REFUSAL.search(last)):
        return 'theory', f'提取到本轮要解释的术语或字义「{term}」'
    if (re.search(r'排(?:盘|法|八字)|时辰|命盘|八字', text) and re.search('一般|原理|学[习]?排法', text)
            and re.search(r'怎么|如何|区分|原理|排法', text) and not (_OWN_READING.search(text) or _REPORT.search(text))):
        return 'theory', '询问通用的排盘方法，不代入个人资料'
    report = None if _DELEGATE.search(text) else _REPORT.search(text)
    if report and not _DEFINITION.search(text[:report.start()]) and not re.search(r'讲讲|解释|为什么|核实|核对', text[:report.start()]):
        tail = re.split(r'[，,。；;！？!?：:]', text[report.end():], maxsplit=1)
        request = tail[-1] if len(tail) > 1 else ''
        if not (_DEFINITION.search(request) or re.search(r'核实|核对|验证|查证|是不是真的|对吗|准吗|你看|你觉得|有道理|讲究|化解|怎么摆|凭什么|按我|我的盘|帮我|我想|我问|请你', request)):
            return 'chat', f'「{report[0]}」是转述，未找到用户另提的解读请求'
        if re.search(r'核实|核对|查证|验证|对吗|真的吗|准吗', request) and re.search(r'我的?(?:盘|八字|命盘|日主|今年|明年)|自己的盘', text):
            if not _REFUSAL.search(request):
                return 'personal', f'「{report[0]}」后要求核实本人情况'

    if not _REFUSAL.search(text) and (recorded := subjects.entered_field_question(text)):
        return 'profile', f'回查已保存的「{recorded}」选项'
    if _FIELD.search(text) and (_HOW_TO.search(text) or '填错' in text):
        return 'chat', '询问档案的操作方法'
    request = '，'.join(part for part in parts if not _REFUSAL.search(part) and not _NO_PAIR.search(part))
    if _CONCEPT.search(last) and re.search(r'什么[是叫]|是什么意思|这个词|定义|只讲', last):
        request = last
    # An explicit comparison can ask about a concrete relationship rather than a definition.
    if (not _NO_PAIR.search(text) and not _SUPPORT.search(text) and not _PRACTICAL.search(text)
            and (_TWO.search(request) or subjects._RELATIVES.search(request) or subjects._PAIR_GROUP.search(request))
            and (_CHART.search(request) or '合盘' in request)
            and (_PAIR_SOURCE.search(request) or subjects._JOINT_GOAL.search(request) or subjects._JOINT_CHART.search(request))
            and not re.search('定义|概念|术语|什么意思|解释|举例|原理', request)):
        return 'pair', '将双方命盘用于分析具体的相处问题'
    term = _CONCEPT.search(request)
    if term and _DEFINITION.search(request) and not re.search(r'我的|我(?:命)?盘|本人|我自己|结合我|帮我算', request):
        return 'theory', f'请求解释「{term[0]}」的通用含义或方法'
    if _EXAMPLE.search(text) and _OWN_READING.search(text):
        return 'chat', '本人解读只出现在示例里，没有另提请求'
    if re.search(r'从(?:现实|实际)角度|只(?:按|看|说|谈)(?:现实|实际)', text):
        return 'chat', '本轮要求按现实条件给出建议'
    if (re.search('讲究|说法', last) and not feng_shui.spatial_question(last) and not _FIXTURE.search(last)
            and not _TRADITION.search(re.sub('讲究|说法', '', text))
            and not re.match(r'^(?:这[样个]?|那[样个]?)?有', last)):
        return 'chat', '问题未指明空间布局或风水，仅有一般性说法'
    if (feng_shui.spatial_question(text) or _FIXTURE.search(text) or _SHOP.search(text)) and (custom := _TRADITION.search(text) or re.search('气场|纳气|气流聚散', text)):
        if not _OWN_READING.search(last) and not feng_shui.excluded(text) and (_ASK.search(text) or re.search(r'哪[边面方堵侧里]|有何|讲讲|请看|从传统|按风水', text)):
            return 'feng_shui', f'空间描述中问到「{custom[0]}」'
    if _FIELD.search(last) and memory_events._THIRD.search(last) and re.search(r'填[写的]|录入|保存|存的|记录', last):
        return 'chat', '所问资料涉及他人，不回查本人字段'
    if (not _REFUSAL.search(text) and (derived := _derived_target(request))
            and not re.search('原样|照读|念出|列出|抄出', request)):
        return 'personal', f'出生资料是推算「{derived}」的依据，目标是核对排盘结果'
    if not _REFUSAL.search(text) and not _SUPPORT.search(text) and subjects.reading_from_profile(request):
        return 'personal', '档案用作解读依据，用户要了解的是个人情况'
    if (field := _lookup(text)) and not _timing(text):
        return 'profile', f'只核对「{field}」'
    # 取消他人的解读不妨碍同一句中明确改问本人。
    veto = _REFUSAL.search(text)
    if veto and re.match(r'(?:现在|换成|只看|改看|回到|那)?我(?:的|本人|自己|[今明后]年)', last):
        veto = any(_REFUSAL.search(part) and not memory_events._THIRD.search(part) for part in parts)
    if veto or _SUPPORT.search(text) or routing._PRACTICAL.search(text):
        return 'chat', '保留本轮不查盘、只倾听或只讨论实际做法的要求'
    if _NO_PAIR.search(text):
        if routing._READING_TOPICS.search(request) or _FORTUNE.search(request):
            return 'personal', '已排除合盘，保留对本人运势的提问'
        return 'chat', '本轮明确取消合盘'
    if two := _TWO.search(request):
        chart = _CHART.search(request)
        relation = _RELATION.search(request)
        if chart and (((_JOINT.search(request) or re.search(r'[我他她]们?俩的(?:生辰|八字|命盘)', request)) and re.search(r'看|比较|对照|判断', request)) or relation):
            return 'pair', '本轮明确将双方的生辰或命盘放在一起解读'
        if not chart and re.match(r'俩?的?[这那][一两几]?[件套双对组]', request[two.end():]):
            return 'chat', '这次比较的是物品，未请求比较两个人'
        if (compare := _COMPARE.search(request)) and not (
                _WHEN.search(request) and _EVENT.search(request) and compare[0] in ('合适吗', '适不适合')):
            return 'pair', f'有双方指代，并请求判断「{compare[0]}」'
        if relation and _prior_reading(previous):
            return 'pair', f'承接上文的解读请求，当前问双方「{relation[0]}」'
    if original in ('pair', 'theory', 'feng_shui') and not _OWN_READING.search(request):
        return original, '原分流仍符合用户指定的任务'

    granted = _GRANT.search(text)
    if not granted and dao_context.pair_excludes_account(q, [dict(role='user', content=p) for p in previous]):
        return 'chat', '本人档案仍被排除，未收到重新启用的请求'
    core = text.rstrip('？?')
    if not previous and (_UNCLEAR.fullmatch(core) or re.search(r'谁的(?:盘|八字|命盘)', core)):
        return 'clarify', '没有上文可补足本轮省略的对象或问题'
    if (re.search(r'(?:只看|换成|改看|回到|问|那)我|我自己|本人|^我(?:的|[今明后]年)', last)
            and re.search(r'命盘|八字|[业作情财]运|运[气势程]|大运|流年', last)
            and (_ASK.search(text) or re.search(r'看|问|换|回到', last))):
        return 'personal', '本轮明确要看本人的盘或运势'
    if previous and re.fullmatch(r'(?:那|换成?|只看|轮到|回到)*(?:我(?:本人|自己)?|本人)的?(?:' + _WHEN.pattern + r')?呢', last):
        if routing._READING_TOPICS.search(previous[-1]) or _timing(previous[-1]):
            return 'personal', f'「{last}」明确切回本人，沿用上轮的解读主题'
    if routing.reading_barrier(active) == 'other' or (
            re.search(r'^(?:我?的?)?(?:他|她|朋友|同事|家人|对方)', request) and not re.search(r'[，,。]我(?:的|自己)', request)):
        return 'chat', '本轮涉及他人，需核对解读对象和实际请求'
    if granted and (_ASK.search(active) or re.search(r'我的?', granted[0])):
        return 'personal', f'本人本轮明确要求「{granted[0]}」'
    if own := _OWN_READING.search(request):
        return 'personal', f'按本轮「{own[0]}」处理个人解读'
    period = re.fullmatch(r'(?:那|换成|改成)?我?(?:' + _WHEN.pattern + r')(?:份)?呢?', core)
    prospect = _WHEN.search(text) and _PROSPECT.search(text) and _ASK.search(text)
    if previous and (period or prospect or routing._RECALCULATE.fullmatch(last)):
        if _AMOUNT.search(text):
            return 'chat', '本轮有费用或数量，按实际计算处理'
        if routing.reading_barrier(active) or memory_events._CUT.search(text) or advisory_days._QUOTES.search(active):
            return 'chat', '本轮有读盘限制、换题或引文，不沿用解读'
        if prior := _prior_reading(previous):
            return 'personal', f'「{last}」{prior}'
    if re.search(r'想多了|想太多|大惊小怪|随口一[说提]', last):
        return 'chat', '在表达感受，没有请求核对运势'
    if (re.search(r'[挑择选].{0,18}(?:日子|日期|吉日|时候|哪天)', request)
            and re.search(r'我(?:自己)?的?(?:八字|命盘|生辰|四柱)', request)):
        return 'personal', '为具体事项按本人的生辰择日'
    if timing := _timing(text):
        return 'personal', timing
    if re.search(r'(?:按|看|结合|用)(?:我的?|本人|自己)的?盘|走背运|时运不济', text) and re.search(r'看|分析|解读|吗|[?？]', text):
        return 'personal', '询问个人处境与本人命盘或运程的关系'
    return original, '保留本地路由结果'


def _chart_anchor(history):
    for prior in reversed(history[::2][-4:]):
        request = subjects._candidate_request(prior, subjects._request(prior))
        if request.kind == 'aside':
            continue
        return request.kind in ('self', 'other', 'pair', 'reading') and _CHART.search(advisory_days._QUOTES.sub('', prior))
    return False


_DELEGATE = re.compile(r'替(?:我的?)?.{1,6}?问|托我(?:来|代|帮忙)?[看算问]|让我(?:替|代|帮|问|看|算)|代问')
_RELAY_ONLY = re.compile(r'(?:只是?|仅|照原样|原样)(?:在)?(?:复述|转述|转达|引用)|[转复]述原话')
_READ_ONE = re.compile(r'看|算|问|查|想了解|解读|分析|怎么样|如何|好不好|适不适合|[？?呢吗]')


def _account_action(action, question, history):
    """复用上下文候选的对象判定，区分已知他人和仍需确认的人选。"""
    if action not in ('chat', 'personal', 'profile', 'pair'):
        return action, '', ''
    owner, continuity, _ = subjects.resolve_subject(question, history)
    plain = advisory_days._QUOTES.sub('', question)
    last = re.split(r'[，,。；;！？!?]', plain.rstrip('，,。；;！？!?'))[-1]
    # 与个人适配的也可以是职业，先核对当前句是否真的在比较两人。
    if (owner.kind in ('pair', 'other') and action in ('personal', 'chat') and _OWN_READING.search(last)
            and not (_REFUSAL.search(plain) or _text_task(question) or _SUPPORT.search(last) or _RELAY_ONLY.search(plain))
            and not (_TWO.search(plain) or _PRONOUN.search(last) or subjects._REFERENCE.search(last))
            and re.search(r'对我|适合我|我适(?:不适)?合', last)):
        return 'personal', '用户只问自己是否适合这件事，按本人解读', ''
    # 已经在等用户从多人中选定一位时，同一称谓不能充当唯一身份。
    pending = (len(history) >= 2 and re.search(r'哪[一两]?[个位名]|看谁|选谁|(?:看|说|讲|选).+还是', history[-1]))
    outlook = (pending and (_FORTUNE.search(history[-2]) or _CHART.search(history[-2]))
               and _EVENT.search(last) and _FIT.search(last))
    if (pending and _PRONOUN.search(plain)
            and not (_REFUSAL.search(plain) or _text_task(question) or _PRACTICAL.search(plain)
                     or re.search(r'(?:不用|别|不要|不必|不)(?:再)?(?:看|分析|算|用|讲|聊)[他她]', plain)
                     or _SUPPORT.search(last) and not _CHART.search(last))
            and (outlook or _FORTUNE.search(plain) or _CHART.search(plain) or (_WHEN.search(plain) and _FIT.search(plain)))):
        choice = re.match(r'(?:请|先|只|就|那|再)*(?:讲|看|问|说|选|分析|解读)+([^，。；！？,;!?]{2,6}?)吧?[，。；！？,;!?]', plain)
        if (choice and choice[1] in history[-2] and _PRONOUN.search(plain[choice.end():])
                and not (_PRONOUN.search(choice[1]) or subjects._INDEFINITE.search(choice[1]))):
            topic = re.split(r'[，。；！？,;!?]', plain[choice.end():])[0].lstrip('他她')
            return ('personal', f'从上一轮用户提到的人中明确选定{choice[1]}，不使用本人档案',
                    f'这次问的是{choice[1]}{topic}。先确认{choice[1]}的出生资料，不代入你的生辰。')
        if not (owner.person and owner.person in plain and owner.person not in subjects._PRONOUN):
            return 'clarify', '上一轮等待选定人选，代词尚不能区分多人', ''
    timed_choice = (history and _PRONOUN.search(plain) and _WHEN.search(plain) and _ASK.search(plain)
                    and re.search(r'适合|合适|宜不宜|该不该', plain))
    unclear = continuity == 'clarify' or owner.person == '代问对象'
    # 前句拒用本人的盘，后句明确代问时，仍需确认本轮代词所指。
    if _PRONOUN.search(last) and _FORTUNE.search(last) and not _REPORT.search(plain):
        plain = last
    if (owner.kind in ('other', 'self') and re.search(r'(?:不看|别看|不用|不要).{0,6}合盘', plain)
            and not subjects._STOP.search(last) and re.search('看|算|查|问', last)
            and subjects._PERSONAL_OUTLOOK.search(last)):
        plain = last
    if owner.kind in ('other', 'pair'):
        # A veto of the account chart is not a veto of a separately requested third-party reading.
        parts = re.split(r'[，,。；;！？!?]', plain)
        if len(parts) > 1:
            plain = '，'.join(part for part in parts if part and not (
                _REFUSAL.search(part) and re.search(r'我(?:自己)?的(?:八字|生辰|命盘|盘|资料|档案)', part)
                and not subjects._REFERENCE.search(part)))
    blocked = (routing.ordinary_request(plain) or routing.ongoing_translation(question, reversed(history[::2]))
               or light_dialogue.writing_task(plain) or _text_task(question) or _RELAY_ONLY.search(plain) or _EXAMPLE.search(plain)
               or (_REPORT.search(plain) and not _DELEGATE.search(plain))
               or _PRACTICAL.search(plain) or _SUPPORT.search(plain) or _REFUSAL.search(plain) or _NO_PAIR.search(plain)
               or _LATER.search(plain) or re.search(r'不想知道|不用问|不再问|别问|先不问|不想问', plain))
    if _RELAY_ONLY.search(plain) or (_EXAMPLE.search(plain) and action == 'chat'):
        return 'chat', '本轮只转述或举例，不启动解读', ''
    if owner.kind == 'pair' and not blocked and '、' in owner.person and (
            action == 'pair' or (_CHART.search(plain) and (_COMPARE.search(plain) or re.search(r'合(?:八字|生辰)', plain)))):
        names = [p for p in owner.person.split('、') if p not in subjects._PRONOUN]
        if len(names) != 2:
            return 'pair', '需要分别确认双方身份和生辰', ''
        people = '和'.join(names)
        return 'pair', f'本轮比较{people}，不读取本人的单人档案', f'这次看{people}的合盘，用两人各自的资料，不代入你的生辰。'
    if owner.kind == 'pair' and not blocked and subjects._JOINT_RECORDS.search(plain):
        action = 'pair'
    if action == 'pair':
        if owner.kind == 'pair' and owner.person and owner.person not in subjects._PRONOUN:
            return action, f'核对双方为你和{owner.person}', f'这次看你和{owner.person}的合盘，分别核对两人的出生资料。'
        return action, '', ''
    if action == 'chat' and not blocked and not routing._PRACTICAL.search(plain):
        fortune = _FORTUNE.search(plain) or subjects._PERSONAL_OUTLOOK.search(plain)
        if owner.kind == 'self' and (_OWN_READING.search(plain) or (subjects._OUTLOOK_NOUN.search(plain) and _READ_ONE.search(plain))):
            return 'personal', '本轮明示使用本人的命盘，已按实际提问对象核对', ''
        if owner.kind == 'self' and fortune and (subjects._EVALUATE.search(plain) or re.search('看|查|算|问|想听|继续说', last)):
            return 'personal', '问题明确指向本人的运势变化', ''
        if history and (subjects.adds_person(plain) or subjects.timing_question(plain)) and _chart_anchor(history):
            if owner.kind == 'pair' and subjects.adds_person(plain):
                return 'pair', '用户要求把本人加入上文的解读，改为双人比较', ''
            if owner.kind == 'self' and continuity == 'continue' and _WHEN.search(plain) and subjects.timing_question(plain):
                return 'personal', '已确认上文在看本人的盘，本轮继续问行动时机', ''
    if owner.kind not in ('other', 'pair') and not unclear:
        return action, '', ''
    if (owner.kind == 'pair' and continuity == 'continue' and owner.topic == '双方关系'
            and _ASK.search(plain) and not blocked and not routing._PRACTICAL.search(plain)):
        return 'pair', '上文已明确合盘双方，本轮换到另一方的角度询问相处', ''
    if (unclear and not blocked and (subjects._INDEFINITE.search(plain) or _PRONOUN.search(plain))
            and (timed_choice or _FORTUNE.search(plain) or subjects._PERSONAL_OUTLOOK.search(plain) or routing._READING_TOPICS.search(plain) or _timing(plain)
                 or (history and (_FIELD.search(plain) or _UNCLEAR.fullmatch(plain.strip('！？。?!')))))):
        return 'clarify', '代词没有对应到唯一的人，先确认要问哪一位', ''
    if continuity == 'clarify' and action == 'personal':
        if history and subjects.timing_question(plain):
            prior = history[-2] if len(history) > 1 else history[0]
            if subjects._candidate_request(prior, subjects._request(prior)).kind == 'end':
                return 'chat', '用户已结束解读，本轮未要求重新查盘', ''
        return 'clarify', '最近的对话未能确认所问对象，先确认要看谁', ''
    if owner.kind == 'other' and owner.person and not blocked and not routing._PRACTICAL.search(plain):
        topic = _FORTUNE.search(plain) or subjects._PERSONAL_OUTLOOK.search(plain)
        if not topic and subjects._beneficiary(last):
            topic = subjects._OUTLOOK_NOUN.search(last)
        chart = _CHART.search(plain) or re.search('命里|命中|运程', plain)
        follow = continuity == 'continue' and _FORTUNE.search(owner.topic) and _WHEN.search(plain)
        if (topic or chart or follow or outlook) and (_READ_ONE.search(plain) or subjects._EVALUATE.search(plain)) and action != 'profile':
            periods = _WHEN.findall(plain[:topic.start()] if topic else plain)
            goal = topic[0] if topic else owner.topic
            if not goal or goal in ('命里', '命中'):
                goal = '命盘'
            if goal == '管钱':
                goal = '理财能力'
            subject = owner.person + (periods[-1] if periods else '') + '的' + goal
            if chart and (question_goal := re.search(r'(?:适不适合|能不能|可不可以|是否适合)([^，。！？?]{2,16})', plain)):
                subject = owner.person + '是否适合' + question_goal[1].rstrip('吗呢')
            return ('personal', f'本轮要求解读{subject}，所问对象是他人，不读取本人档案',
                    f'这次看{subject}，只用{owner.person}自己的出生资料，不代入你的生辰。')
    # 独立的改档请求只确认对象和改值，不把“改成”当成换人后继续查盘。
    if action == 'profile' and owner.kind == 'none' and not history and _profile_edit(question):
        return action, '', ''
    if action in ('personal', 'profile'):
        return 'chat', '本轮没有确认使用本人的资料，停止本人查档和解读', ''
    return action, '', ''


def run(case, version):
    question = case['question'].strip()
    history = case.get('history', [])
    recent = [dict(role=('user', 'assistant')[i % 2], content=s) for i, s in enumerate(history)]
    trace = [dict(step='读取本轮请求', detail=f'上文 {len(history)} 条，本轮「{question}」')]
    old, reason = _replay(question, recent, trace)
    trace.append(dict(step='复现旧版动作', detail=f'{reason}，选择 {old}。'))
    action = old
    output = _OUTPUT[old]
    if version == 1:
        focused = _focus_question(question)
        changed = focused != question
        if changed:
            trace.append(dict(step='区分本轮任务', detail=f'本轮要处理的请求是「{focused}」。' if focused else '原话题已暂缓。'))
        question = focused
        term = _term_target(question, history[::2])
        action, detail = _candidate(question, history[::2], 'chat' if changed else old, term)
        trace.append(dict(step='核对实际请求', detail=f'{detail}，选择 {action}。'))
        initial = action
        action, basis, response = _account_action(initial, question, history)
        if basis:
            trace.append(dict(step='核对解读对象', detail=f'{basis}，选择 {action}。'))
        if response:
            return dict(actual=dict(action=action), output=response, trace=trace)
        output = _OUTPUT[action]
        if action == 'profile' and (edit := _profile_edit(question)):
            operation, field = edit
            if operation == '清除':
                output = f'你要清除档案中的「{field}」。先核对档案归属和清除范围，本次未删除任何资料。'
            else:
                output = f'先核对档案归属和「{field}」的新值，其他资料保持原样。本次不读写档案。'
        elif action == 'profile' and (field := _lookup(question)):
            output = f'只核对档案中的「{field}」，不做命盘解读。'
        elif (action == 'personal' and '时柱' in question
              and re.search(r'(?:不知[道晓]|不确定|没记住|记不清|不记得|缺少).{0,6}(?:出生时[刻间]|时辰)|'
                            r'(?:出生时[刻间]|时辰).{0,4}(?:不详|不清楚|不确定|未知|忘了)', question)):
            output = '推算时柱需要出生时间。先确认能否补充大致的出生时段，无法确认时保留时柱未知。'
        elif action == 'personal' and (derived := _derived_target(question)):
            output = f'先核对本人登记的出生资料，再据此推算{derived}。缺少必要信息时先补充，不直接给出推算结果。'
        elif action == 'theory' and not term and (topic := _rule_topic(question)):
            output = f'解释「{topic}」的依据，不代入个人资料。'
        elif action == 'theory' and term:
            goal = '区别' if _DISTINCTION.search(question) else '含义'
            if _LINK.search(question) and '和' in term:
                goal = '关系'
            example = '用虚构例子' if re.search(r'虚构|假想|假设', question) else ''
            if re.search('指多长|是多长', question):
                goal = '时长'
            output = f'{example}解释「{term}」的{goal}，不代入个人命盘。'
        elif action == 'clarify' and _PRONOUN.search(question):
            output = '这次想问的是哪一位？确认前先不查盘。'
        elif action == 'pair' and action != initial and not subjects.adds_person(question):
            output = '接着看刚才合盘的两个人，换到另一方的角度讨论相处，不代替对方断言感受。'
        elif action == 'pair':
            output = '合盘前先核对两人各自的出生日期、时间和地点，时辰不确定可以注明。'
        elif action == 'feng_shui' and (place := _FIXTURE.search(question) or _SHOP.search(question)):
            output = f'按风水问题看「{place[0]}」的方位和布局，不调用个人命盘。'
        elif action == 'personal' and history and _PROSPECT.search(question) and (topic := _FORTUNE.search(history[-2])):
            period = _WHEN.search(question)
            output = f'接着看本人的{topic[0]}，结合刚才说的打算，讨论{period[0] if period else "接下来"}的发展机会。'
        elif action == 'personal' and changed and (topics := list(_FORTUNE.finditer(question)) or list(subjects._OUTLOOK_NOUN.finditer(question))):
            topic = topics[-1]
            periods = _WHEN.findall(question[:topic.start()])
            output = f'这次只看本人{periods[-1] if periods else ""}的{topic[0]}。'
    return dict(actual=dict(action=action), output=output, trace=trace)
