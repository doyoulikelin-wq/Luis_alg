"""Project only first-person dietary clauses, independent of unsolicited callbacks."""
from dataclasses import dataclass, replace
import re

import advisory_routing
import feng_shui
import impression_questions as questions


_MEAL = re.compile(
    r'忌口|饮食习惯|饮食偏好|吃饭习惯|食物过敏|吃(?:什么|啥|哪|点|些|的口味)|(?:爱|喜欢|不|不能|不爱)吃.{0,6}(?:吗|么|哪|啥|来着|[？?])|'
    r'饮[品料]|茶饮|早点(?:摊|店|吃|[。！？!?]|$)|[奶果花]茶|咖啡|果汁|[喝吃]的(?=吧|呢|[，。！？!?]|$)|喝(?:什么|啥|哪)|'
    r'食材|[凉热小]菜|[简正]餐|[零小]食|夹心|浇头|面包|三明治|沙拉|[素肉烤]串|烧烤|面馆|蔬菜|吃面(?!试)|吃的[一-龥]{1,5}$|'
    r'(?:[吃喝做煮蒸拌炒煲订买点烤配冲带装挑选]|[一几][份碗盘杯袋]).{0,7}(?:[饭粥汤]|肉(?!体)|面(?!积|试|向|子|临)|菜|串|冰)(?=[，,。！？!?]|$|[当吃喝吧呀呢吗])|'
    r'配[料菜]|蘸水|[蘸小拌]料|调味[料品]|(?<!画的)饼(?!图)|披萨|蛋糕|便当|饭盒|[菜饭餐]馆|饭店|'
    r'口味|[早午晚中夜]餐|[早午晚中]饭|夜宵|宵夜|外卖|点[菜餐单]|挑[菜餐]|选[菜餐]|下饭菜|菜[单谱品系]|食谱|做[饭菜]|下厨|餐厅|'
    r'饺子|水饺|锅贴|馄饨|包子|云吞|包(?:点|什么|啥|哪种|哪样|个)(?:什么|啥)?(?:好|呢|[？?]|$)|(?<!露)馅|'
    r'(?:做|炒|点|煮|买|推荐|搭配|选).{0,8}(?:菜|汤|饭|面条|食材|配料|小吃|主食|火锅|锅底)')
# A food word identifies a topic, not permission to personalize it.
_CHOICE = re.compile(
    r'推荐|建议|适合|合适|挑|选|(?<!不)想[吃喝]|搭配|(?:列|写|出).{0,4}(?:清单|配方)|'
    r'(?:买|用|挑|选|加|搭)(?:些|点)?(?:哪|什么|啥)|哪[一二两几三四五六七八九十\d]+[道份样种款]|'
    r'(?:点|买|定|订|调|搭|配|拿|盛|装|挑|来|做|加|冲|凑)[一二两几三四五六七八九十\d]*[个点袋套餐张锅壶份杯碗盘道样种]|'
    r'(?:哪|什么|啥).{0,3}(?:味[儿道]?|好喝)|采购|点[菜餐外]|订[家餐]|(?:给|为).{1,6}买(?:饮[料品]|[早午晚][饭餐])|[选挑调配包做]馅|'
    r'(?:吃|喝|煮|包|炒|点|买|做|放|换|配|调|蒸|备|拌)(?:点|些|个)?(?:哪|啥|什么|点|些|个)|'
    r'(?:哪|什么|啥).{0,4}(?:馅|好吃|好做|下饭)|(?:怎么|怎样|如何|咋).{0,4}(?:做|煮|包|调|搭|配|点菜)|'
    r'(?:帮我|给我|为我|安排|设计|来|定|列|写|出).{0,8}(?:菜单|食谱|菜谱|清单|[早午晚中夜][餐饭])')
_PREFERENCE = re.compile(r'[吃喝]不惯|忌口|饮食(?:偏好|习惯)|吃饭习惯|口味|食物过敏|(?:我|本人).{0,12}(?:爱|喜欢|不能|不)[吃喝]|'
                         r'(?:吃|喝|菜|食物|食材).{0,8}(?:避开|不碰|不沾|忌)|(?:不碰|不沾|避开).{0,8}(?:菜|食物|食材)')
# The requested output may describe food without choosing any for the diner.
_NON_MEAL = re.compile(
    r'提醒|备忘|(?:代写|写|拟)(?:一|几)?[条句段封]|'
    r'包装|外袋|图案|调色|发票|订单号|小说|广告|文案|剧本|虚构|故事|台词|扮演|练习题|题目|选择题|道题|翻译|译成|改写|润色|转述|例句|引用|'
    r'下拉菜单|菜单栏|界面|按钮|排版|模板|招牌(?!菜)|标题|起名|取名|名字|标语|口号|价格|成本|证件|'
    r'阴影|构图|比喻|成语|造句|含义|什么意思|知识|由来|典故|怎么读|拼音|吃点亏|吃点苦|包[包车场月裹]|背包|红包|承包')
_NO_USE = re.compile(r'(?:别|不要|不用|不许|不必|无需|不想|不准|禁止).{0,6}(?:根据|依据|照着|按照|套用|参考|考虑|结合|沿用|管|用)'
                     r'|(?:别|不要|不用|不必|无需)(?:再)?把[^，,。；;！？!?]{1,12}(?:算[进在]|计入)'
                     r'|(?:忽略|(?:别|不要|不用|不许|不必|无需|不准|禁止|不)(?:再|去|你|帮我|替我|继续)*(?:看|翻|查|想|回忆|调取|读取|按|参考|考虑|管))'
                     r'[^，,。；;！？!?]{0,10}(?:口味|饮食|忌口|偏好|喜好|聊天|记录|信息|记忆|历史|[说提聊][过的])'
                     r'|(?:忌口|偏好|喜好|口味|习惯|记录|记忆).{0,6}(?:放[在到]?一边|搁置|不算|不用|忽略|别管)')
_OTHER = re.compile(r'爸|妈|哥|姐|弟|妹|侄[儿子女]|外甥|爷爷|奶奶|外婆|外公|邻居|搭档|爱人|朋友|同事|同学|室友|(?<!其)他|她|客人|客户|家里?人|家属|孩子|女儿|儿子|老人|老婆|老公|对象|伴侣|'
                    r'(?:为|给|替|按|照)(?!我|自己|着我|照我|现在|目前|如今|平时|以前|之前|原来).{1,6}(?:推荐|选|点|做|挑|包|口味|忌口)')
_INDIRECT = re.compile(r'翻译|译成|改写|润色|转述|台词|扮演|剧本|代写|文案|例句|假如|假设|如果|要是|比如|角色|原话|说[，,:：]|听说|示例|举例|示范|题目|段子|故事|引用')
_RETIRE = r'抹[掉去]|划掉|停[用掉]|不再?适用|过时了|(?:都|全|给我)忘了'
_REMOVE = re.compile(_RETIRE + r'|删|忘掉|忘了这|忘记|清空|清除|移除|(?:别|不要|不必|不用|不想|不许|无需|忽略|不再)(?:再|你|考虑|参考|按|照|用|记|存|提|管|结合|理会|我的|以前|之前)*'
                     r'(?:用|提|存|记|保留|按|参考|考虑|管|忌口|口味|偏好|记忆)|不算数|记错|说错|不是我|(?:不要|别).{0,16}(?:记住|记下|保存|带上|带进|提及|带入|考虑|结合|参考|沿用)')
_TEMP = re.compile(r'今天|今晚|这次|这一?[顿餐回]|最近|暂时|这几天|这周|明天|以前|之前|过去|昨天|曾经|偶尔|这阵|上次|这段时间')
_FILLING = re.compile(r'馅|饺子|水饺|锅贴|包子|云吞|馄饨|包(?:点|什么|啥|哪种|哪样|个)')
_TASTE = r'(?:清淡|辣|酸|甜|咸|重口|麻辣|微辣|中辣|特辣|酸甜|咸鲜|偏甜|偏咸|偏辣|少油|少盐|低盐|低糖|无糖|素食)'
_HABIT = r'(?:长期|常年|平常|日常|平时|经常|常常|一直|一向|一贯|向来|历来|总是|从来|每次|通常|一般|都|从|自小|打小|从小到大|从小|(?:这么|这|好|十几|几)?多年(?:来)?)'
_SELF = r'(?:现在|如今|目前|一直以来|平常|平时|通常|一般)?我(?:本人|自己|个人|常(?=[吃喝点买])|是|现在|已经|如今|又|重新|比较|特别|很|最|更|也|就|其实|' + _HABIT + r'){0,5}'
_MEASURE = r'一(?:丁点|点儿?|口|滴|颗|粒|片|块|勺|根|丝)'
_ATTITUDE = re.compile(_SELF + r'(?:不喜欢|讨厌|不爱|喜欢|偏爱|爱)(?![吃喝])([一-龥]{1,7})(?=[，,。；;！!]|$)')
_AVOID = re.compile(r'避开|挑[出掉]|去掉|不放|不加|拿掉')
_PAIRING = re.compile(r'(?:常|总|每次|长期|搭|拿|用|喜欢)[^，,。；;！!]{0,6}?(?:配|拌|蘸|加|煮|炒|烤|吃|喝)([一-龥]{1,7})(?=[，,。；;！!]|$)')
_INVERTED = re.compile(_SELF + r'(?:' + _MEASURE + r'([一-龥]{1,8})|([一-龥]{1,8}?)' + _MEASURE + r')(?:都|也)不[吃喝碰沾]')
# Keep a flavour statement tied to the food named by its speaker. A
# preference about a smell, colour or design alone isn't a dietary fact.
_UNACCUSTOMED = re.compile(_SELF + r'[吃喝]不惯([一-龥]{1,7}?)(?:的?味(?:道|儿)?)?')
_FOOD_FIRST = re.compile(r'(?:用)?([一-龥]{1,7}?)(?:(?:[做制煮调](?:成|出来)?|味[道儿]?)的([一-龥]{1,6}))?'
                         + _SELF + r'(?:都)?(?:不爱|不喜欢|不太喜欢|不)[吃喝]')
_FACT = re.compile(_SELF +
    r'(?:(?P<verb>(?:不能|不太能|不喜欢|不爱|讨厌|不太|不|只|喜欢|爱|偏爱|忌|可以|能|开始)[吃喝]|[吃喝]不了|不碰|不沾|的?忌口(?:是(?:不吃|不碰)?)?|对|吃)'
    r'(?:的(?:只|就)?(?:是|有))?(?P<item>[\u3400-\u9fff、]{1,36}?)'
    r'(?P<end>严重过敏|过敏|了)?|(?:喜欢|偏爱|爱|口味|的口味|吃得|吃的)(?:比较|偏好是?|偏|很|是)?(?P<taste>'+_TASTE+r')|(?P<diet>纯?素食(?:者|主义者)?|纯素主义者))'
    r'(?:一点|一些|的口味|口味|的|啊|哦|呀|呢|吧)?')
# Consumption verbs also take medication, idioms and unrelated objects. Accept
# only short ingredient names or food categories, including in allergies.
_FOOD = re.compile(
    r'[菜肉鱼虾蟹蛋奶葱姜蒜椒茄瓜豆菇菌笋藕芋薯米面饭糖油盐酱茶酒汤粥饼糕梨桃橙果枣仁鸡鸭鹅牛羊蛙贝螺肠肝肚甜辣酸咸荤素柿芹葵粟麦橘柑柚杏梅](?:子|角|片|丁|丝|块|末|泥|粒|干|粉|苗|芽|叶|花|条|仁)?$|'
    r'(?:西兰花|花椰菜|西葫芦|西蓝花|包子|饺子|水饺|锅贴|馄饨|云吞|甜点|甜品|麻辣烫|火锅|烧烤|咖啡|面粉|米粉|淀粉|花生|香椿|茴香|薄荷|芥末|芥蓝|萝卜|木耳|海鲜|河鲜|海带|紫苏|芹菜|虾皮|胡椒|虾米|山药|豆腐|豆制品|乳制品|'
    r'奶制品|内脏|下水|海产品|贝类|坚果|麸质|面筋|燕麦|水果|榴莲|芒果|香料|生冷|辛辣|油腻|麻辣|清淡|甜食|主食|刺身|生食|熟食)$')
# Additional food types in first-person consumption clauses only. Keep the
# shared order grammar independent of new ingredients and beverage classes.
_PLANT = re.compile(r'[根茎叶芽籽笋花蕊苗草藤苔菌菇麻莓萄蓉](?:干|酱)?$')
_DRINK = re.compile(r'(?:饮[料品]|茶饮|果饮|汽水|苏打水|泡水|开水|矿泉水|纯净水|汁|浆|乳|奶|茶|酒|咖啡|可乐|拿铁|美式|汤|粥)$')
_INVALID = re.compile(r'药(?!$)|(?<!山)药|胶囊|抗生素|激素|处方|补剂|抑郁|失眠|安眠|维生素|胰岛素|止痛|治疗|医生|医院|病|'
                      r'不|什么|怎么|哪|啥|吗|谁|画的饼|因为|时候|但是|如果|的话|还是|就会|需要|请|帮|别|想|说|了')
_UNSAFE_ITEM = re.compile(r'营养片|止血|消炎|感冒|输液|止咳|口服|糖浆|疫苗|保健|镇痛|抗过敏|中成|抗菌|回头草|身份证|电话|住址|密码|隐私|账号|资料|验证码|银行卡|姓名|地址|病历|证件')
_REASSIGN = re.compile(r'(?:习惯|忌口|口味|偏好)(?:其实|本来)?是([^。！？，,]{1,8})的(?:[。！？，,]|$)')
_RELEASE = re.compile(r'(?<!不是)(?:别|不用|无需|不必|不需要|不再需要)(?:再|替我|帮我|为我){0,3}(?:避开|忌口|忌掉)'
                      r'|(?:现在|如今|目前)?我(?:现在|如今|目前|已经)*(?:能|可以)[吃喝]了')
_REVOKE = re.compile(r'删|移除|清除|清空|忘[掉记]|忘了刚才|作废|撤销|撤回|取消|失效|'
                     r'(?:别|不要|不再|禁止|不用|不允许|不许|不准|永久停)(?!(?:再|老|总|主动)*提)[^，,。；;]{0,12}(?:用|保存|记住|参考|考虑|保留|留着?|当[成作])')
_DENY = re.compile(r'不是我(?!(?:' + _OTHER.pattern + r'))|我(?:从来|并|根本)?没(?:有)?说过?|^你记错|这(?:句话|条|个说法)?不对|'
                   r'不[吃喝].+的是我|[那这](?:个|条)?是我.{1,8}的(?:忌口|口味|饮食偏好|习惯)')
_PREVIOUS = re.compile(r'(?:[上前这那]一?|前面那|刚才那|刚刚那)(?:条|句|项)|刚[才刚](?:说|提)|这不是我的|这不算|[那这](?:个|条)?是我.{1,8}的(?:忌口|口味|饮食偏好|习惯)')
_SILENT = re.compile(r'(?:别|不要|不再|不准|不许)(?:再|老|总|主动)*(?:提|问)')
_KEEP = re.compile(r'(?:不要|别|不用|不必|不许|不准)(?:再)?(?:[把将][^，,。；;！？!?]{1,24})?'
                   r'(?:删|清空|清除|抹了|忘掉|忘记|移除|作废|撤销|' + _RETIRE + r')')
_ONE_TURN = re.compile(r'暂时|(?:这|本)一?[次回轮顿]|今天(?!开始|起)|今晚')
_LIFT = re.compile(r'我(?:现在|已经|其实|又|如今|重新)*(?:不是不吃|不忌|不再忌|不再避开|(?:能|可以|开始)[吃喝][^，,。]{1,10}了|(?:现在|已经)吃[^，,。]{1,10}了)')
_QUOTED_OWNER = re.compile(r'(?:请)?(?:记住|记下|保存)(?:我的?(?:原话|忌口|口味|饮食偏好))?[：:，, ]*')
_ITEM_LIST = re.compile(r'、|和|以及|及|还有')


# Ignore generic archive rows before sentence splitting and attribution.
_CANDIDATE = re.compile(r'[吃喝素惯忌敏味碰沾删反厌爱喜忘清移错别不要忽无译譯幕翻语文作废撤取消失禁没tT]|只[加放要]|[糖冰]|' + _RETIRE + '|' + _TASTE)


def suppress_history(text):
    # Use on the original user turn, before splitting refusals. A quoted
    # command alone is not a request to change personal information.
    request = questions._QUOTE.sub('', text).strip()
    if feng_shui.TRANSLATION.search(text) or _INDIRECT.search(request):
        return False
    if _LIFT.search(request):
        return True
    control = (_REVOKE.search(request) or _DENY.search(request) or _REMOVE.search(request)
               or _SILENT.search(request) or request.startswith('不是') and questions._QUOTE.search(text))
    return bool(control and (_PREVIOUS.search(request) or dietary_turn(text)
                             or re.search(r'偏好|饮食|记忆|口味|食物|过敏|这条记录', text)))


_MEDICINE = re.compile(r'(?<!山)药|服用|胶囊|抗生素|胰岛素|处方|补剂|抗抑郁|安眠片|维生素')
_MEAL_CONTEXT = re.compile(
    r'[早晚午中夜][餐饭]|做饭|用餐|聚餐|点[餐菜]|买[饭菜]|下单|喝[点啥]|喝什么|自己喝|下厨|只给|只为|给.{1,8}做|换我|轮到我|做给|包饺子|'
    r'只有.{1,9}吃|[想要来给]吃|吃[饭啥]|吃什么|一个人吃|自己吃|给.{1,8}吃|只吃')


# Keep the dish and ingredient together: a topping preference is not a
# general restriction on that ingredient.
_SCOPED = re.compile(
    _SELF + r'(?P<action>吃|喝|买|点|的(?=[一-龥]{1,7}只[加喝放要]))(?P<base>[一-龥]{1,7}?)'
    + _HABIT + r'{0,3}(?P<choice>不放|不加|不碰|不沾|不蘸|不吃|不爱吃|不喜欢吃|不要|去掉|只加|只放|只喝|只要|喝|要|(?:喜欢|偏爱|爱)?[多少]?[加放撒])'
    r'(?P<option>[一-龥]{1,8}?)的?')
# A quantified refusal can qualify the preceding dish in the same sentence.
_SEASON_TAIL = re.compile(_MEASURE + r'([一-龥]{1,7})(?:也|都)不[要放加撒]')
# A level belongs to the dish and the dimension, not the individual value.
_LEVEL = r'(?:不加糖|[一二三五七]分糖|(?:完全|一点也)?(?:不|微|少|偏|中|重|特|超|多|低|半|无|全|去)?[辣甜咸糖冰盐油])'
_LEVEL_CHANGE = re.compile(r'(?:改|换|调|更新)[成为]')
_LEVEL_EDIT = re.compile(
    r'(?:请|帮我|麻烦|把|将|我的?|现在|(?:以前|之前|原来)记的){0,5}'
    r'(?:(?:[吃喝点买])?([一-龥]{1,7}?)的?(?:口味|辣度|甜度|糖度|冰量)?(?:偏好|喜好|记录)?)??'
    rf'(?:从?({_LEVEL}))?(?:改|换|调|更新)(?:成|为)了?({_LEVEL})[吧了]?')
_DRINK_OPTION = re.compile(r'低因|脱因|无因|去冰|少冰|冰|冰块|珍珠|椰果|芋圆|奶盖|奶精|糖浆|低糖|半糖|无糖|全糖|[一二三五七]分糖|糖|奶|牛奶|燕麦奶|豆奶')
_DRINK_TEMP = re.compile(r'([冰冷凉温热])饮(?:料|品)?')
_SERVED = re.compile(r'(?<![很太真好天气])([冰冷凉温热])(?!箱|天|气|冻|水澡)(?:的)?[^，,。！？!?喝想来买吃配]{0,4}?(?:饮|茶|奶|汁|咖啡|拿铁|美式|水|酒|汤)')
_BEVERAGE = re.compile(r'饮[料品]|喝|[茶奶酒汁浆杯]|咖啡|拿铁')


def level_edit(sentence, facts):
    """Change one existing order preference without copying a correction as a new fact."""
    if (len(_LEVEL_CHANGE.findall(sentence)) != 1
            or _TEMP.search(re.sub(r'(?:以前|之前|原来)记的', '', sentence))):
        return None
    for part in re.split('[，,]', sentence):
        if match := _LEVEL_EDIT.fullmatch(part):
            break
    else:
        return None
    base, old, new = match.groups()
    if (not old and not base) or old and old[-1] != new[-1]:
        return None
    named = set(re.findall(r'我(?:现在|以后|要|改)*[吃喝点买]([一-龥]{1,7}?)(?=一点|不|要|只|了|，|,|$)', sentence.replace(match[0], '')))
    if base:
        named.add(base)
    matches = [(k, fact) for k, source in facts.items()
               if k.endswith(':' + new[-1]) and (fact := _SCOPED.fullmatch(source))
               and (not named or named == {fact['base']})
               and (not old or old == (fact['choice'] + fact['option'] if fact['choice'].startswith('不') else fact['option']))]
    if len(matches) == 1:
        key, fact = matches[0]
        choice = '' if new.startswith('不加') else '要'
        return key, fact[0][:fact.start('choice')] + choice + new


def _reassigned(text):
    return any(_OTHER.search(m[1]) for m in _REASSIGN.finditer(text))


def _ingredient(name, verb='', culinary_context=False):
    if len(name) > 9 or _INVALID.search(name) or _UNSAFE_ITEM.search(name) or _OTHER.search(name):
        return False
    if _DRINK.search(name) or (culinary_context and re.fullmatch('[醋葱姜蒜盐糖油酱椒]', name)):
        return True
    if '喝' in verb:
        return False
    # Test the source ingredient before accepting a processed form.
    stem = re.sub(r'(?:碎|丸子?|蓉|丁|末|泥|干|酱|头)$', '', name)
    if any(_FOOD.search(term) or _PLANT.search(term) for term in {name, stem}):
        return True
    # A food pairing, measurement or explicit taste has a stronger culinary sense
    # than a bare 不吃 or 不碰. Require a short noun, not an open-ended clause.
    return bool((culinary_context or verb in ('爱吃','喜欢吃','不爱吃','不喜欢吃','讨厌吃','偏爱吃'))
                and re.fullmatch(r'[一-龥]{2,4}', name)
                and not re.search(r'一套|亏|苦头|闭门羹|[这那我的你他她]|合同|文件|表格|电脑|工作|证券|股票|病|素$|片$|丸$|胶$|酸$', name))


def _food_use(text):
    if _AVOID.search(text) and _food_topic(text):
        return True
    return any(_ingredient(match[1]) for match in _PAIRING.finditer(text))


def dietary_turn(text):
    if _food_use(text):
        return True
    if any(_ingredient(m[1]) for m in _ATTITUDE.finditer(text)):
        return True
    return bool(_reassigned(text) or (_LEVEL_CHANGE.search(text) and _LEVEL_EDIT.search(text))
                or _SCOPED.search(text) or _INVERTED.search(text)
                or re.search(r'[吃喝]不惯|不吃|不碰|不沾|不太吃|(?:不|不能|不爱|不喜欢|喜欢|只|爱|偏爱|讨厌)喝|喝不了|纯素|素食|不太能吃|不能吃|不爱吃|不喜欢吃|吃不了|喜欢吃|爱吃|讨厌吃|忌口|吃素|吃辣|只吃|食物过敏|'
                          r'我对.{1,12}过敏|口味(?:偏好|改|调|换)|我(?:的)?口味|我(?:喜欢|偏爱|爱|吃得|平时吃得).{0,3}清淡', text))


# Keep local order constraints distinct from personal preferences. A number
# alone is insufficient: a clause may also describe work or health.
_NUMBER = r'[一二两三四五六七八九十百千万零〇半几\d]+'
_COUNT = r'(?:(?:今天|今晚|我们|一共|有|共|总共|其中|还有|另有|共计|另外){0,3}' + _NUMBER + r'(?:个?人|位|个|名)|剩下的人|其余的人)'
_GROUP_DIET = re.compile(_COUNT + r'(?:都)?(?:只吃|吃|不能吃|不吃|不碰|不爱吃|不要|忌)([\u3400-\u9fff、]{1,10})')
_ORDER_DETAIL = re.compile(_COUNT + r'(?:点菜|用餐|吃饭|聚餐|订餐)?|(?:每人|人均|总)?预算(?:是|不超过|最多)?' + _NUMBER + r'(?:元|块钱?)?')
_GROUP_CHANGE = re.compile(r'(?:现在|这次|今天)?(?:大家|所有人|我们)(?:都)?(?:能|可以|开始)吃([\u3400-\u9fff]{1,10}?)了?')
_ORDER_FOLLOW = re.compile(r'几份|几道|几人|点什么|多来|少来|再加|再来|再减|送过来|总价|预算|餐费|菜钱|怎么分|多少钱|怎么调整')


def order_terms(text):
    terms = []
    for clause in re.split(r'[，,。；;！!？?\n]', text):
        clause = clause.strip()
        match = _GROUP_DIET.fullmatch(clause) or _GROUP_CHANGE.fullmatch(clause)
        if match and not _INVALID.search(match[1]) and _FOOD.search(match[1]):
            terms.append(clause)
        elif _ORDER_DETAIL.fullmatch(clause):
            terms.append(clause)
    return terms if any(_GROUP_DIET.fullmatch(t) or _GROUP_CHANGE.fullmatch(t) for t in terms) else []


def current_order(rows, clean, controls, question, meal):
    """Only the current group's explicit quantities and food constraints."""
    if (not meal and not _ORDER_FOLLOW.search(question)) or diner(question) or not allows(question):
        return {}
    orders = {}
    previous = None
    for row in rows:
        if row['role'] != 'user':
            continue
        text, key = clean(row), row['id']
        if key in controls:
            if _PREVIOUS.search(text):
                orders.pop(previous, None)
            else:
                orders.clear()
        elif not (questions._QUOTE.search(text) or _INDIRECT.search(text)):
            if diner(text) and _MEAL_CONTEXT.search(text):
                orders.clear()
            if (terms := order_terms(text)):
                for term in terms:
                    if change := _GROUP_CHANGE.fullmatch(term):
                        for k, old in orders.items():
                            orders[k] = [t for t in old if not (_GROUP_DIET.fullmatch(t) and change[1] in t)]
                orders[key] = terms
        previous = key
    return orders


def current_limit(text):
    # Keep only the temporary meal instruction, never a whole mixed turn.
    limits = []
    for sentence in re.split(r'[。；;！!\n]', text):
        when = re.search(r'今天|今晚|这次|这一?[顿餐回]|暂时', sentence)
        if when and allows(sentence):
            local = DietaryMemory('', True)
            local.observe(None, sentence[:when.start()] + sentence[when.end():])
            if local.active:
                limits.append(when[0] + '，'.join(local.active.values()))
    return '。'.join(limits)


_DISH_COUNT = re.compile(r'(?:挑|选|推荐|点|配|来|加)(?:上|出)?' + _NUMBER + r'道(?!题|工序|关|光)')
_FOLLOW_CHOICE = re.compile(
    r'(?:挑|选|点|加|换|来|配|调|搭|推荐|放)(?:个|些|点|一下|'+ _NUMBER + r'[个道份样种杯碗])?'
    r'(?:什么|啥|哪[些个]|别的|其他的)?[呢吧呀呗。？！!?]*$')
_INGREDIENT_LIST = r'(?:列|写|开)(?:一下|出|份|个)?(?:原料|食材|配料)'
_CANCEL_CHOICE = re.compile(r'(?:别|不要|不用|不必|不想|无需)(?:再|你|帮我|给我|替我)*(?:选|挑|推荐|搭配|点[菜餐]|安排|' + _INGREDIENT_LIST + r')')


# Cooking and serving questions can omit the dish, while an ordinary
# recommendation with its own object cannot inherit a food topic.
_PREPARE = re.compile(
    r'(?:拌|放|加|撒|调|搭|配|冲|炒|煮|煲|蒸|点|挑|买|做|装)(?:些|点|个)?(?:啥|什么|哪种)(?=好|吃|喝|进|才|会|合适|(?:回来|来)?[煮炒煲拌做]|[呢呀啊？?]|$)'
    r'|(?:怎么|怎样|如何|咋).{0,3}(?:搭|调|配|拌|煮|冲|做|点)(?=一|好|吃|喝|才|比较|合适|[呢呀啊？?]|$)'
    r'|' + _INGREDIENT_LIST + r'|(?:什么|啥|哪[样种些])菜(?!单)'
    r'|([搭配调拌])一\1|(?:哪种|什么|啥).{0,4}(?:好喝|好吃|顺口|佐餐|下饭)')
_RECALL_FOOD = re.compile(r'记得|记不记得|想得起来|回忆|回想|说过|提过|聊过|(?:之前|以前|上次)我?说')
# Recalling an earlier preference is distinct from scheduling a reminder.
_REMIND_TASTE = re.compile(r'提醒(?=(?:一下|下)?我(?:以前|之前|原来|曾经|上次|说过|提过|讲过|的)[^，。！？]{0,12}(?:忌口|口味|饮食偏好))')
_NO_RECALL = re.compile(r'(?:别|不必|不要|不用|不许|无需|不准|禁止)(?:再|去|帮我|替我|继续)*(?:回忆|回想|调取|翻查)')
_INGREDIENT_QUERY = re.compile(r'[吃喝点买]([一-龥]{1,7}?)(?:' + _HABIT + r'){0,3}(?:不[要用]?|别|只)[加放配蘸沾].{0,3}(?:哪|什么|啥)')
_DINING_DETAIL = re.compile(r'爱[吃喝蘸]|喜欢|习惯|讲究|加[糖奶冰]|去掉|不[放加碰沾蘸用]|避开|忌口|口味')
_ASK_DETAIL = re.compile(r'哪|什么|啥|几分|多少|怎么|怎样|如何|来着|[吗么][？?]?$')
_PAIR_DETAIL = re.compile(r'不(?:想|要|用|能|爱|喜欢)?[加放配蘸沾撒]|'
                          r'(?:配[菜料]|调味[料品]|浇头|小料).{0,8}我(?:平时|从来)?不[吃喝碰用]')
_LEVEL_QUERY = re.compile(r'几分糖|甜度|糖度|辣度|冰量')
_SILENT_CHOICE = re.compile(r'(?:别|不用|不必|无需|不要|禁止)(?:再|特意|主动|跟我|对我)*(?:复述|重复|列出|提|说|讲|告诉我)'
                            r'|(?:推荐|建议|帮我[选挑点]|替我[选挑点]|搭配|选[个一两]|挑[个一两])')


def _pair_recall(text):
    # The dish, an omitted ingredient and a question may span clauses.
    # Resolve the actual dish against stored keys, never a guessed menu.
    if not _ASK_DETAIL.search(text):
        return False
    recall = _RECALL_FOOD.search(text)
    if (recall or '我' in text) and (scope := _INGREDIENT_QUERY.search(text)):
        return bool(recall or _ingredient(scope[1], culinary_context=True))
    return bool(recall and (_PAIR_DETAIL.search(text) or _LEVEL_QUERY.search(text)))


def preference_recall(text):
    """Only an explicit question permits naming an otherwise silent preference."""
    if _SILENT_CHOICE.search(text) or _NO_RECALL.search(text):
        if (_SILENT.search(text) and not _NO_RECALL.search(text)
                and re.search(r'(?:现在|今天|这次)我?自己问', text)):
            return bool(_RECALL_FOOD.search(text) and _PREFERENCE.search(text))
        return False
    if _REMIND_TASTE.search(text) or _pair_recall(text):
        return True
    if re.search(r'我(?:刚才?|之前|以前|上次|平时|现在|通常)?(?:说过?|提过)?(?:[吃喝]不惯|(?:喜欢|爱|不(?:爱|喜欢|能)?)的?[吃喝碰])(?:哪|什么|啥)', text):
        return True
    if _RECALL_FOOD.search(text) and re.search(r'我(?:现在|以前|平时)?(?:能|可以)[吃喝]', text):
        return True
    if _PREFERENCE.search(text) and re.search(r'变化|变了|变过|不同|区别', text) and re.search(r'[？?]|哪些|什么|有何', text):
        return True
    if _PREPARE.search(text) and not _RECALL_FOOD.search(text):
        return False
    return bool((_PREFERENCE.search(text) or _DINING_DETAIL.search(text))
                and _ASK_DETAIL.search(text) and (not _CHOICE.search(text)
                or _RECALL_FOOD.search(text) and re.search(r'(?:什么|哪些|啥)(?:饮食|吃饭|口味|忌口)', text)))


def _food_topic(text):
    text = re.split(r'吃完[早午晚中夜]?[饭餐]|[早中午晚夜][饭餐](?:之?后|时|的时候)', text)[-1]
    if _MEAL.search(text):
        return True
    own = re.fullmatch(r'(.{1,8}?)我(?:自己|本人|一个人)[吃喝]', text)
    if own and _ingredient(own[1]):
        return True
    # A serving may be named before the topping action or in a separate clause.
    serving = re.match(r'(.{1,8}?)(?:顶上|上面|里面|里)?(?:加|撒|放|配|搭|换)', text)
    if (serving and _DRINK.search(serving[1])
            or re.search(r'我的|[这那一]杯', text) and _DRINK.search(text)):
        return True
    # An ingredient before a preparation verb can supply the topic too.
    topic = re.match(r'(.{1,8}?)(?:(?:冲|泡|煮|熬|拌|烤|蒸|炒)好了?|(?:怎么|怎样|如何|咋)(?:搭|配|煮|拌|炒|调)(?=$|[好才着吃喝搭配味呢呀啊？！!?]))', text)
    if topic and (_FOOD.search(topic[1]) or _DRINK.search(topic[1])):
        return True
    # A food suffix only has meaning in the object of a culinary action.
    action = re.search(r'(?:买|加|搭|配|用|选|挑|做|炒|烤|吃|喝|煮|煲|炖|点|订|带)(?:点|些|哪种|什么|几样|几种)?', text)
    if not action:
        return False
    item = re.split(_HABIT + r'|比较|合适|适合|好吃|不[爱加放蘸沾]|回来|混着|当|做|上[车桌]|[吧呢呀啊]', text[action.end():], maxsplit=1)[0]
    return bool(item and len(item) <= 9 and (_FOOD.search(item) or _DRINK.search(item)))


def meal_request(question):
    """Recognise active food selection or deliberate recall, before deciding who eats."""
    text = questions._QUOTE.sub('', question)
    if _NON_MEAL.search(_REMIND_TASTE.sub('', text)) or _MEDICINE.search(text):
        return False
    if (_REMIND_TASTE.search(text) or _pair_recall(text)
            or re.search(r'我(?:现在|以前|平时)?(?:能|可以)[吃喝]', text) and _RECALL_FOOD.search(text)):
        return True
    if (_PREFERENCE.search(text) and not _CANCEL_CHOICE.search(text)
            and re.search(r'记得|记不记得|回忆|说过|提过|什么|哪些|哪种|啥|[？?]', text)):
        return True
    previous = False
    recalling = _RECALL_FOOD.search(text) and _DINING_DETAIL.search(text)
    for part in re.split(r'[，,。；;！？!?\n]', text):
        if not part or _CANCEL_CHOICE.search(part) or re.search(r'不想[吃喝]', part):
            previous = False
            continue
        meal = _food_topic(part)
        # An explicit diner can ask for a dish by its qualities alone.
        if (previous and part.startswith(('有没有', '有哪些', '有什么')) and '的' in part
                and _FOOD.search(part.rstrip('呢吗呀啊')) and diner(text) == 'self'):
            return True
        if meal and recalling:
            return True
        if _DISH_COUNT.search(part) and (meal or previous or re.search(r'[店馆餐饭菜]', text)):
            return True
        if meal and _CHOICE.search(part):
            return True
        if (meal or previous) and (_PREPARE.search(part) or _CHOICE.search(part) and _FOLLOW_CHOICE.search(part)):
            return True
        previous = meal or previous and bool(re.fullmatch(r'我?(?:觉得|嫌|有点).{0,3}[苦甜咸淡辣酸]', part))
    return False


def possible_meal(question):
    """An elliptical ingredient choice still needs a local culinary cue."""
    if (_NON_MEAL.search(question) or _MEDICINE.search(question)
            or _CANCEL_CHOICE.search(question) or not allows(question)):
        return False
    if not (_CHOICE.search(question) or _PREPARE.search(question)
            or re.search(r'(?:夹|搁|配|加|放|佐餐)(?:点|些|个)?(?:啥|哪|什么|几种|好吃)', question)):
        return False
    return any(_food_topic(part) or re.search(r'烘焙|法棍|贝果|吐司|可颂|面点|面团|馍|果酱|酱料', part)
               for part in re.split(r'[，,。；;！？!?\n]', question))


_SERVING_CHOICE = re.compile(r'(?:哪一?|[挑选点订]一)[份道盒杯碗盘](?=好|合适|呢|吧|呀|啊|[，,。！？!?]|$)')
_ALTERNATIVES = re.compile(r'[、和或]|还是')
_OWN_PORTION = re.compile(r'我(?:本人|自己|一个人)[吃喝]')


def candidate_choice(question, previous):
    """Only allow the router to resolve a choice with actual dining context."""
    if not allows(question) or _MEDICINE.search(question) or _CANCEL_CHOICE.search(question):
        return False
    if not (_SERVING_CHOICE.search(question) or _ALTERNATIVES.search(question)
            and (_CHOICE.search(question) or re.search(r'[帮替给]我[定订选挑点]', question))):
        return False
    if _food_topic(question) or _OWN_PORTION.search(question):
        return True
    return bool(previous and allows(previous) and not _MEDICINE.search(previous)
                and not _CANCEL_CHOICE.search(previous) and _food_topic(previous)
                and (diner(question) == 'self' or diner(previous) == 'self'
                     or '我' in previous and _MEAL_CONTEXT.search(previous)
                     or re.search(r'我(?:该|要|想)?[点选挑订]', question)))


def menu_matches(question, active):
    # A bare choice between two unfamiliar names can also be a change of
    # subject. Require a named food, serving unit or an actual dining verb.
    return bool(_food_topic(question) or _SERVING_CHOICE.search(question)
                or _OWN_PORTION.search(question)
                or any(term in question for key in active for term in key.split(':')))


def meal_followup(question, recent):
    """Complete an omitted dish only from the adjacent local user turn."""
    if not recent or _CANCEL_CHOICE.search(question) or not allows(question) or _MEDICINE.search(question):
        return False
    if not (_PREPARE.search(question) or re.fullmatch(
            r'(?:再|那|就|多|少|还|帮我|给我|替我|麻烦|你|里面)*' + _FOLLOW_CHOICE.pattern, question)):
        return False
    previous = recent[-1]
    return bool(allows(previous) and not _MEDICINE.search(previous)
                and not _CANCEL_CHOICE.search(previous) and _food_topic(previous))


# “帮我”是请求人。“给我自己选”才明确指定此刻的用餐者。
_SELF_DINER = re.compile(
    r'我(?:这|那|自己[这那]?)(?:一)?[份杯碗盘块]|我(?:该|要|打算|想)(?:吃|喝|挑|点|选)|换我(?!的|[爸妈哥姐弟妹])|轮到我|(?:只有|只剩|就|(?<!不)是)我[吃喝]|我(?:今天|今晚)?只[吃喝]|我(?:自己|本人|一个人|独自|也?来吃|也?要吃|也?想吃|吃什么|吃啥)|(?:给|为|适合)我(?![的家爸妈哥姐弟妹爱老朋同])|'
    r'(?:给|为)自己|(?:我不吃|我爱吃|我喜欢吃|我不能吃)(?:什么|哪|啥)')
_OWN_TASTE = re.compile(_SELF + r'的?(?:忌口|口味|饮食习惯|喜好|偏好)')
_FOR_ANOTHER = re.compile(
    r'(?:[小阿老][一-龥]|老师|同桌|叔叔|阿姨|姥姥|姥爷)(?:的[这那]?|那|这)(?:一?[份碗盘杯]|饭|餐|菜)|'
    r'(?:给|为|替)(?!自己|我)[一-龥]{2,6}的(?:[吧了呢]|$)|(?:给|为|替)(?!自己|我[这那吃喝])[^，,。；;！？!?]{1,8}?(?:订|做|选|挑|点|准备|买|问|推荐|包|吃|喝|搭配|配[个份碗杯])'
    r'|(?:[小阿老][一-龥]|[一-龥]{1,3}(?:先生|女士))(?:一个人|独自|单独|自己)(?:吃|喝|用餐)'
    r'|(?:买|带|送|寄|留|做)给(?!我|自己)[一-龥]{2,6}$'
    r'|我(?:只(?:是)?|仅仅?)?(?:负责|帮忙)?代[选挑点买订]|帮(?!我|自己|忙)[一-龥]{2,5}?(?:代?[买选点订挑]|搭配)'
    r'|(?:只给|只为|只做给)(?!我(?:[吃喝做选挑点]|自己|本人|一个人)|自己)')


_EXCLUDE_DINER = re.compile(r'(?:不用|不必|无需|不要|别)(?:管|考虑|顾及|算上)(?:我的?)?(?:' +
                             _OTHER.pattern + r')')


def diner(text):
    # A declined topping is not a declined meal. Do not transfer another
    # person's request or reported speech to the account owner.
    if _pair_recall(text) and '我' in text:
        if (_OTHER.search(text) or _FOR_ANOTHER.search(text) or _INDIRECT.search(text)
                or re.search(r'代问|替人问|帮人问', text)):
            return 'other'
        return 'self'
    who = None
    for part in re.split(r'[，,。；;！？!?\n]', questions._QUOTE.sub('', text)):
        # A declined diner cannot overrule the selected one.
        if re.search(r'(?:不是|不再|别|不用|不必|不要)(?:给|替|为|帮)', part):
            continue
        # Remove only the requester preposition, keeping “给我妹妹” intact.
        part = _EXCLUDE_DINER.sub('', part)
        # A recalled preference belongs to its owner, not the person remembering it.
        target = re.sub(r'(?:按|照)(?:你)?(?:记得|记下|知道|了解)的(?=我)', '', part)
        target = re.sub(r'[给为替帮]我代(?=[选挑点买订])', '我', target)
        target = re.sub(r'[给为替](?=我(?:自己|本人|一个人|[想选挑点订做准备推搭配买调定来]|建议|量身))', '', target)
        if _OTHER.search(target) or _FOR_ANOTHER.search(target):
            who = 'other'
        elif (_RECALL_FOOD.search(target) and '我' in target and _DINING_DETAIL.search(part)
              or re.search(r'我(?:本人|自己)?(?:不|不爱|不能|不喜欢)?(?:吃|喝|碰)(?:什么|哪|啥)', part)
              or re.search(r'(?:哪|什么|啥).{0,8}我(?:自己|本人)?不[吃喝]', part)):
            who = 'self'
        elif re.search(r'我(?:自己|本人)?(?:今天|这次|这顿)?不[吃喝](?:了|的)?$', part):
            if (food := _FOOD_FIRST.fullmatch(part)) and _ingredient(food[1]):
                continue
            who = 'other'
        elif re.search(r'我(?:自己|本人)?(?:不[吃喝分拿]|只负责|只是帮|不参加)', part):
            continue
        elif _SELF_DINER.search(target) or (who != 'other' and (_SELF_DINER.search(part) or _OWN_TASTE.search(part))):
            who = 'self'
    return who


def allows(question):
    question = _EXCLUDE_DINER.sub('', question)
    return not (diner(question) == 'other' or _REMOVE.search(question) or _NO_USE.search(question) or _NO_RECALL.search(question)
                or questions._QUOTE.search(question) or _NON_MEAL.search(_REMIND_TASTE.sub('', question))
                or re.search(r'(?:假[设如]|如果|要是)我(?:不[吃喝碰]|忌口)', question))


def response_request(text):
    """Separate mutations from the task. A use veto still governs the request."""
    if (_NO_USE.search(text) or _NO_RECALL.search(text) or _INDIRECT.search(text)
            or questions._QUOTE.search(text) or _NON_MEAL.search(text)):
        return text
    parts = re.split(r'(?<=[，,。！？!?；;\n])', text)
    if len(parts) < 2:
        return text
    keep = []
    for part in parts:
        if (_SILENT.search(part) or _DENY.search(part) or _reassigned(part) or clears_diet(part)
                or _REVOKE.search(part) or _REMOVE.search(part) or _OWNER_CHANGE.search(part)
                or _OBJECT_OWNER.fullmatch(part.rstrip('，,。！？!?；;\n'))
                or _COPULA_OWNER.match(part) and _OTHER.search(part)):
            continue
        keep.append(part)
    request = ''.join(keep)
    return request if request != text and meal_request(request) else text


_NONFACT = re.compile(r'小说|虚构|演戏|编造|设定|帮我写|替我写|模仿|告诉我|对我说|跟我说|[她他]说')
_OLD_LIMIT = re.compile(
    r'(?:以前|之前|过去|原来|旧的)(?:我?(?:说|提|讲)过?)?的?'
    r'(?:(?:那条|那个|那项)?(?:饮食)?忌口|(?:不(?:爱|喜欢|能)?[吃喝]|不碰)的那[个样种项])'
    r'[，,]?我(?:现在|已经|如今)*(?:没有|没|不再有|[吃喝]惯|习惯|能[吃喝]|可以[吃喝])了')
_REPORTED_REQUEST = re.compile(r'(?:刚才|刚刚|之前|先前|上次)我?(?:让|叫|请|嘱咐)你')
_RESET = re.compile(r'我(?:自己|本人|现在|如今|已经|再也)*(?:(?:没有|没|不再|不)忌口|什么都(?:能|可以)?吃|都能吃)(?:了|啦|的)?$'
                    r'|(?:我的?)?(?:全部|所有|以前的|之前的|旧的)?(?:饮食)?忌口(?:全部|都)?(?:作废|撤销|取消)(?:了)?$')


_RESTRICTION = re.compile(r'不(?:太能?|爱|喜欢|能)?[吃喝碰沾]|忌口|过敏|讨厌|[吃喝]不了|只吃素|素食')
_POINTER = re.compile(r'(?:请|把|将|帮我|以前|之前|刚才|我|说的|删除|删掉|忘掉|抹掉|停用|别再存){0,6}'
                      r'[这那]一?[条句项](?:记录|记忆|偏好|忌口)?(?:都|也)?(?:删掉?|删除|忘掉|抹掉|停用|作废|别再存)?[了吧]*')


_PRESERVE = re.compile(r'(?<!别)(?<!不要)(?<!别再)(?<!不再)(?:保留|留着|继续记|照旧|不变|只留)|[别不]动'
                       r'|(?:还是|仍然|依旧)不[吃喝碰]')
_NEW_FACT = re.compile(r'(?:请?记住)?(?:我?(?:现在|如今|目前)|我不[吃喝碰沾])')
_PREDICATE = r'(?:不(?:爱|能|喜欢)?[吃喝]|不碰|喜欢[吃喝]|对)[一-龥、]{1,12}?'
_OWNER_CHANGE = re.compile(rf'({_PREDICATE})(?:的人?)?(?:其实)?(才?是|不是)([^，,。！？!?；;]{{1,8}})')
_OBJECT_OWNER = re.compile(r'([一-龥]{1,8}?)是(.{1,6}?)(不[吃喝碰])的')
_COPULA_OWNER = re.compile(rf'(?:而|其实|才)?是(.{{1,6}}?)({_PREDICATE})(?=[，,。！？!?；;\n]|$)')
_CORRECT = re.compile(r'^(?:上次|之前|刚才)?(?:我|你)?(?:更正|纠正|[说讲记弄][错反])(?:了|一下)?[，,]')
_INVERT_LIFT = re.compile(r'([一-龥]{1,8}?)(?:我)?(?:现在|已经|如今)?(?:都)?(?:能|可以)([吃喝])了')


def _normalize(sentence):
    """Resolve who asserted a predicate before splitting the remaining facts."""
    corrected = _CORRECT.match(sentence)
    sentence = _CORRECT.sub('', sentence)
    # A replacement has two targets even when the speaker omits a comma.
    sentence = re.sub(r'((?:以前|之前|过去)?我(?:以前|之前|过去)?不[吃喝][一-龥、]{1,10}?)'
                      r'[，,]?(?:现在)?改[成为]我?(?=不[吃喝])', r'\1，改成', sentence)
    parts = re.split('[，,]', sentence)
    if len(parts) > 1:
        # An object in the request ("delete A, recommend B") must not become
        # a second deletion target. Keep an embedded direct edit intact.
        parts = [part for part in parts if _REVOKE.search(part) or _OWNER_CHANGE.search(part)
                 or _reassigned(part) or _food_use(part) or not (_PREPARE.search(part) or meal_request(part))]
    if not parts:
        return
    first = re.sub(r'^(?:现在|原来|其实|(?:之前|上次|刚才)说的)', '', parts[0])
    if corrected and (other := _COPULA_OWNER.fullmatch(first)) and _OTHER.search(other[1]):
        yield '不是我' + other[2]
        parts.pop(0)
    elif (obj := _OBJECT_OWNER.fullmatch(first)) and (_OTHER.search(obj[2]) or obj[2] == '我'):
        yield ('我' if obj[2] == '我' else '不是我') + obj[3] + obj[1]
        parts.pop(0)
    elif assignment := _OWNER_CHANGE.fullmatch(first):
        predicate, copula, person = assignment.groups()
        mine = person in ('我', '我自己', '我本人')
        if mine or _OTHER.search(person):
            follow = parts[1] if len(parts) > 1 else ''
            if copula != '不是' or mine or re.fullmatch(r'(?:而|才)?是我(?:自己|本人)?', follow):
                yield ('我' if mine == (copula != '不是') else '不是我') + predicate
                rest = parts[2:] if re.match(r'^(?:而|才|不)?是', follow) else parts[1:]
                if rest:
                    yield '，'.join(rest)
                return
    elif (other := re.fullmatch(rf'(.+?)才是({_PREDICATE})的(?:那个)?', first)) and _OTHER.search(other[1]):
        yield '不是我' + other[2]
        parts.pop(0)
    elif len(parts) > 1:
        if (claim := re.fullmatch(rf'是我({_PREDICATE})', first)) and parts[1].startswith('不是') and _OTHER.search(parts[1]):
            yield '我' + claim[1]
            parts = parts[2:]
        elif (old := re.fullmatch(rf'不是(.+?)({_PREDICATE})', first)) and _OTHER.search(old[1]) and parts[1] == '是我':
            yield '我' + old[2]
            parts = parts[2:]
        elif first.startswith('不是') and _OTHER.search(first) and (claim := re.fullmatch(rf'而?是我({_PREDICATE})', parts[1])):
            yield '我' + claim[1]
            parts = parts[2:]
        elif first.startswith('我不吃的是') and parts[1].startswith('不是') and not _OTHER.search(parts[1]):
            yield '不是我不吃' + parts[1][2:]
            parts.pop(1)
        elif (old := re.fullmatch(rf'(?:以前|之前|过去)?我(?:以前|之前|过去)?({_PREDICATE})', first)) and re.match(r'改[成为]我?不[吃喝碰]', parts[1]):
            yield '不是我' + old[1]
            parts.pop(0)
    for i, part in enumerate(parts):
        if (lift := _INVERT_LIFT.fullmatch(part)) and all(_ingredient(item, lift[2]) for item in _ITEM_LIST.split(lift[1])):
            parts[i] = f'我现在能{lift[2]}{lift[1]}了'
        elif re.match(r'改[成为]我?不[吃喝碰]', part) or i and re.match(r'不[吃喝]的是', part):
            parts[i] = '我' + re.sub(r'^改[成为]我?', '', part)
        elif i and '我' in first and not _OTHER.search(first) and re.match(r'(?:现在|如今|目前)?(?:不能|能|可以)[吃喝]', part):
            parts[i] = '我' + part
        elif ok := re.fullmatch(r'我(?:现在)?([吃喝])(.+?)没问题了', part):
            parts[i] = f'我现在能{ok[1]}{ok[2]}了'
    if parts:
        yield '，'.join(parts)


def _split_controls(text):
    # A past statement ends at the present one. A temporary qualifier
    # ("暂时改了，我现在…") still governs the following clause.
    if re.match(r'(?:(?:以前|之前|过去)我|我(?:以前|之前|过去))', text):
        text = re.sub(r'[，,]我(现在|如今|目前)(?!(?:能|可以)[吃喝]了)', r'，\1我', text)
    for sentence in re.split(r'[，,](?=(?:现在|如今|目前)我(?!(?:能|可以)[吃喝]了)|(?:以后)?(?:别|不要)(?:再|主动)*提)', text):
        # Separate a preserved target or a fresh declaration from a deletion.
        if (re.search('[，,]', sentence) and not questions._QUOTE.search(sentence) and not _REPORTED_REQUEST.match(sentence)
                and (_REVOKE.search(sentence) or _REMOVE.search(sentence) or _RELEASE.search(sentence))):
            # A deletion can refer back to the previous clause. Keep those
            # together, excluding any explicitly retained items.
            if re.search(r'(?:^|[，,])(?:原有?|所有|全部)?(?:记录|记忆|档案)(?:都)?(?:别动|不变|照旧)', sentence):
                continue
            parts = [p for p in re.split('[，,]', sentence) if not (_KEEP.search(p) or _PRESERVE.search(p))]
            if not parts:
                continue
            sentence = '，'.join(parts)
            if any(_NEW_FACT.match(p) and not _RELEASE.search(p) for p in parts[1:]):
                for part in parts:
                    yield re.sub(r'^(现在|如今|目前)(?=不[吃喝])', r'我\1', part)
                continue
        yield sentence


def _statements(text):
    for raw in re.split(r'[。！!；;\n]', text):
        if not raw:
            continue
        for sentence in _normalize(raw):
            yield from _split_controls(sentence)


def clears_diet(text):
    """A current, explicit reset takes effect before scanning the archive."""
    if _INDIRECT.search(text) or _NONFACT.search(text) or questions._QUOTE.search(text):
        return False
    for part in re.split(r'[。；;！!，,\n]', text):
        if _RESET.fullmatch(part.strip()):
            return True
    return False


@dataclass(frozen=True)
class Fact:
    """The last assertion for a food or a dish:attribute, in archive order."""
    text: str
    lifted: bool
    previous: str = ''
    usable: bool = True


def _named_fields(sentence, keys):
    """Match whole objects, including a dish immediately followed by its topping."""
    terms = {part for key in keys for part in key.split(':')}
    if not terms:
        return set()
    # First consume the longest non-overlapping span. Require both edges even
    # if the longer object has never appeared in this account.
    names = sorted(terms, key=len, reverse=True)
    found = list(re.finditer('|'.join(map(re.escape, names)), sentence))
    result = set()
    for index, match in enumerate(found):
        start = found[index - 1].end() if index else 0
        end = found[index + 1].start() if index + 1 < len(found) else len(sentence)
        left, right = sentence[start:match.start()], sentence[match.end():end]
        if (left and re.search(r'[一-龥]$', left) and not re.search(
                r'(?:[把将我吃喝加放撒碰沾忌对用的和与及]|关于|避开|吃惯|喝惯|记录|口味|忌口|偏好|'
                r'删除|删掉|清除|撤销|取消|忘掉|忘记|抹掉|移除|参考|不喜欢|讨厌)$', left)):
            continue
        if right and re.match(r'[一-龥]', right) and not re.match(
                r'[的那这我已要能不也都了和与及是]|以及|过敏|现在|以前|如今|目前|吃惯|喝惯|'
                r'记录|口味|忌口|偏好|辣度|甜度|糖度|冰量|少|半|全|无|去|'
                r'删除|删掉|清除|撤销|取消|忘掉|抹掉|停用|作废|失效|别', right):
            continue
        result.add(match[0])
    return result


_FACT_PREFIX = re.compile(r'^(?:请记住|记住|请记一下|请记下|以后记住|记一下|记住了)?(?:(?:我的忌口|我的口味)?[：:])?')


class DietaryMemory:
    def __init__(self, question, allowed, *, withdrawn_fields=None):
        self.allowed = allowed and allows(question) and not clears_diet(question)
        if _reassigned(question):
            self.allowed = False
        self.diner = diner(question)
        self.question = question
        self.filling = bool(_FILLING.search(question) or re.search(
            r'记得|记不记得|不吃什么|不吃哪些|忌口.{0,6}(?:是什么|有哪些|清单|分别)', question))
        self.compare = bool(preference_recall(question) and re.search(r'以前|之前|原来|过去', question)
                            and re.search(r'现在|如今|后来', question))
        self._state = {}
        self.withdrawn_fields = withdrawn_fields or {}
        self.sequence = None
        self.speakers = {}
        self.last_thread = {}
        self.reported = {}
        self.done = False

    @property
    def _facts(self):
        return {key: fact.text for key, fact in self._state.items() if fact.usable and not fact.lifted}

    @property
    def corrections(self):
        if not self.compare:
            return {}
        return {key: f'已更正（原先「{fact.previous}」，后来「{fact.text}」）'
                for key, fact in self._state.items() if fact.usable and fact.previous}

    @property
    def usage(self):
        if not self.allowed:
            return 'none'
        return 'recall' if preference_recall(self.question) else 'silent'

    def _matches(self, key, question):
        if not self.filling and '馅' in self._state[key].text:
            return False
        base, scoped, _ = key.partition(':')
        if scoped and (temperature := _DRINK_TEMP.fullmatch(base)):
            # A temperature qualifies the beverage, not the weather or meal.
            wanted = '冰冷凉' if temperature[1] in '冰冷凉' else temperature[1]
            return any(m[1] in wanted for m in _SERVED.finditer(question))
        if not scoped:
            return True
        return (self._names_dish(base, question)
                or base == '饮品' and _BEVERAGE.search(question)
                or base == '咖啡' and re.search(r'拿铁|美式', question)
                or base == '面条' and re.search(r'吃面|面馆', question)
                or _FILLING.search(base) and self.filling
                or (not _CHOICE.search(question)
                    and re.search(r'记得|说过|以前|我的(?:饮食)?(?:忌口|口味)', question)))

    def _names_dish(self, base, question):
        # Strip longer dish names before trying their substrings.
        for key in self._state:
            other, sep, _ = key.partition(':')
            if sep and other != base and base in other:
                question = question.replace(other, ' ')
        if len(base) == 1:
            return re.search(r'(?:^|[喝吃点要来买煮冲做份杯碗壶的，,。])' + re.escape(base), question)
        return base in question

    @property
    def active(self):
        if not _pair_recall(self.question):
            return {k: v for k, v in self._facts.items() if self._matches(k, self.question)}
        scope = _INGREDIENT_QUERY.search(self.question)
        if scope:
            exact = any(k.startswith(scope[1] + ':') for k in self._state)
            return {k: v for k, v in self._facts.items() if ':' in k
                    and (k.startswith(scope[1] + ':') if exact else k.partition(':')[0].endswith(scope[1]))}
        return {k: v for k, v in self._facts.items() if ':' in k and self._names_dish(k.partition(':')[0], self.question)}

    def preferences(self, prior_text=''):
        """Only the latest eligible local user turn can supply an omitted dish."""
        if not self.allowed:
            return []
        question = self.question
        if self.usage == 'recall' and (target := re.search(r'我(?:现在|以前|平时)?(?:能|可以|不能|不)[吃喝]([一-龥]{1,8}?)了?[吗么]', question)):
            if _ingredient(target[1]):
                fact = self._state.get(target[1])
                return [fact.text] if fact and fact.usable else []
        if _pair_recall(question):
            if level := _LEVEL_QUERY.search(question):
                field = level[0].rstrip('度量')[-1]
                fields = ('甜', '糖') if field in '甜糖' else (field,)
                return [v for k, v in self.active.items() if k.partition(':')[2] in fields]
            negative = _PAIR_DETAIL.search(question)
            return [v for v in self.active.values() if not negative or '不' in v]
        if (prior_text and not _food_topic(question.replace('口味', '')) and allows(prior_text)
                and not _INDIRECT.search(prior_text) and not _NONFACT.search(prior_text)
                and not _OTHER.search(prior_text) and not suppress_history(prior_text)):
            question += ' ' + prior_text
        return [v for table in (self._facts, self.corrections)
                for key, v in table.items() if self._matches(key, question)]

    def observe(self, thread, text, *, sequence=None):
        """Advance a speaker once. Only owner statements can mutate the projection."""
        if thread not in self.speakers:
            self.speakers[thread] = advisory_routing.SpeakerState()
        owner = self.speakers[thread].observe(text)
        self._apply(thread, text if owner else '', sequence)
        return owner

    def _apply(self, thread, text, sequence):
        self.sequence = sequence
        reported = self.reported.pop(thread, '')
        # A reference to the prior message is thread-local and expires on
        # every user turn, even an unrelated one. Keep at most one owner per key.
        previous = {key for key, owner in self.last_thread.items() if owner == thread}
        for key in previous:
            del self.last_thread[key]
        recorded = set()
        if not _CANDIDATE.search(text):
            return
        if feng_shui.TRANSLATION.search(text):
            return
        # Only the surrounding request can authorize acting on a quotation.
        # A period inside the quoted source must not split a deletion request.
        outside = questions._QUOTE.sub('', text)
        if _INDIRECT.search(outside.replace('我的原话', '')) or _NONFACT.search(outside):
            return
        if not questions._QUOTE.search(text):
            # Only an explicit reversal can adopt another person's previous
            # statement. The reference expires after one local user turn.
            if (reported and re.search(r'说反|记反|弄反|不是', text)
                    and re.search(r'(?:^|[，,。])(?:那|这|其实|而)?是我(?:本人|自己|的忌口|不[吃喝])?(?:[，,。！]|$)', text)):
                text = '我' + reported + '。' + text
            if other := re.fullmatch(rf'(.{{1,5}}?)({_PREDICATE})[。！!]*', text):
                if _OTHER.search(other[1]) and not _TEMP.search(text):
                    self.reported[thread] = other[2]
        statements = questions._QUOTE.sub(lambda m: m[0].replace('。',''), text)
        for sentence in _statements(statements):
            if not sentence:
                continue
            request = questions._QUOTE.sub('', sentence).strip()
            if re.search(r'[？?]', sentence) and not re.fullmatch(
                    r'(?:请|麻烦|能不能|帮我|可以)*(?:删除|删掉|忘掉|清除).{1,28}(?:好吗|行吗|可以吗)[？?]', request):
                continue
            if _REPORTED_REQUEST.match(request):
                continue
            if re.fullmatch(r'我(?:现在|已经|如今)*(?:[吃喝]惯了?[一-龥]{1,8}|[吃喝][一-龥]{1,8}[吃喝]惯了)', request):
                if not _OTHER.search(request):
                    self.revoke(request)
                continue
            if _OLD_LIMIT.fullmatch(request):
                # An unnamed singular reference can cross threads only if
                # there is a single unambiguous restriction.
                restrictions = {k for k, v in self._facts.items() if re.search(r'不|忌|过敏|讨厌', v)}
                candidates = (recorded or previous) & restrictions or restrictions
                if len(candidates) == 1:
                    self._drop(candidates)
                continue
            if clears_diet(sentence):
                self._drop(self._restrictions())
                # An unrestricted first-person statement can be qualified by
                # the very next clause. Parse that clause as a fresh fact.
                parts = re.split(r'[，,]', sentence)
                exception = next((b.strip() for a, b in zip(parts, parts[1:])
                                  if a.strip().startswith('我') and _RESET.fullmatch(a.strip())), '')
                restriction = re.fullmatch(r'(?:不过|只是|唯独|唯有|只有|但是|但|就)我?(不.+)', exception)
                if not restriction or _REVOKE.search(request) or _REMOVE.search(request):
                    continue
                sentence = request = '我' + restriction[1]
            denied = _DENY.search(request) or (request.startswith('不是') and questions._QUOTE.search(sentence))
            if denied or _reassigned(request):
                self.revoke(sentence, recorded or previous)
                continue
            if _KEEP.search(request) or (_SILENT.search(request) and not _REVOKE.search(request)):
                continue
            if _RELEASE.search(request) and not _REVOKE.search(request):
                if not (_OTHER.search(request) or _ONE_TURN.search(request)):
                    self._drop(self._restrictions() & _named_fields(request, self._state))
                continue
            if _REVOKE.search(request) or _REMOVE.search(request):
                if not _OTHER.search(request) and (not _ONE_TURN.search(request)
                                                   or re.search(r'删除|删掉|清除|忘掉|忘记', request)):
                    self.revoke(sentence, recorded or previous)
                continue
            if quote := questions._QUOTE.search(sentence):
                if not _QUOTED_OWNER.fullmatch(request):
                    continue
                sentence = quote[0][1:-1]
            if re.fullmatch(r'我(?:以前|之前|过去)不吃.+[，,]我?现在(?:已经)?(?:能|可以)?吃了', sentence):
                self.revoke(sentence)
                continue
            if _LEVEL_CHANGE.search(sentence) and not _OTHER.search(sentence):
                if edit := level_edit(sentence, self._facts):
                    key, clause = edit
                    self.record(key, clause, False)
                    recorded.add(key)
                    continue
            # A past preference can introduce a distinct present-tense correction.
            sentence = re.sub(r'^(?:以前|之前|过去)(?:的|那个|那种)?(?:口味|搭配|偏好|习惯)(?:换|改)[掉了吧]*[，,]'
                              r'(?=我(?:现在|如今|目前))', '', sentence)
            if _TEMP.search(sentence):
                continue
            correction = re.fullmatch(r'(?:更正一下[，,])?我?不是不吃([^，,]+)[，,](?:而?是)(?:我)?(?:不吃)?(.+)', sentence)
            if correction:
                self.revoke(correction[1])
                sentence = '我不吃' + correction[2]
            elif re.match(r'我(?:现在|已经|其实)*(?:不是不吃|不忌|不再忌|不再避开)', sentence):
                self.revoke(sentence)
                continue
            change = re.fullmatch(r'(?:我的?)?口味(?:偏好)?(?:改|换|调)(?:为|成)(' + _TASTE + r')[吧呀]?', sentence)
            if change:
                sentence = '我的口味偏好是' + change[1]
            dish = None
            own = False
            parts = re.split(r'[,，]', sentence)
            for index, part in enumerate(parts):
                clause = _FACT_PREFIX.sub('', part.strip())
                if dish and (tail := _SEASON_TAIL.fullmatch(clause)) and _ingredient(tail[1], culinary_context=True):
                    key = dish + ':' + tail[1]
                    self.record(key, clause, False)
                    recorded.add(key)
                    dish = None
                    continue
                dish = None
                if own:
                    clause = re.sub(r'^(?:也|还|并且|而且|反倒|反而|但是|但|改为)(?:我)?', '我', clause)
                if flavour := _UNACCUSTOMED.fullmatch(clause) or _FOOD_FIRST.fullmatch(clause):
                    item = flavour[1]
                    dish_name = flavour[2] if flavour.re is _FOOD_FIRST else None
                    culinary = bool(dish_name or re.search(r'味[儿道]?$', clause))
                    if (not _OTHER.search(clause) and not _MEDICINE.search(clause)
                            and (not dish_name or _food_topic(dish_name) or _ingredient(dish_name))
                            and _ingredient(item, culinary_context=culinary)):
                        self.record(item, clause, False)
                        recorded.add(item)
                        own = True
                    continue
                if (attitude := _ATTITUDE.fullmatch(clause)) and not re.fullmatch(_TASTE, attitude[1]):
                    # A name or colour alone is not a dietary statement.
                    context = parts[index + 1] if index + 1 < len(parts) else ''
                    if (_ingredient(attitude[1]) and not _OTHER.search(context) and _food_use(context)):
                        self.record(attitude[1], clause, False)
                        recorded.add(attitude[1])
                    continue
                if quantity := _INVERTED.fullmatch(clause):
                    item = quantity[1] or quantity[2]
                    if not _OTHER.search(clause) and _ingredient(item, culinary_context=True):
                        recorded.add(item)
                        self.record(item, clause, False)
                    continue
                if scoped := _SCOPED.fullmatch(clause):
                    action, base, choice, option = scoped.groups()
                    if _OTHER.search(clause) or _MEDICINE.search(clause) or _UNSAFE_ITEM.search(base):
                        continue
                    beverage = action == '喝' or _DRINK.search(base)
                    habit = clause[:scoped.start('base')] + clause[scoped.end('base'):scoped.start('choice')]
                    durable = re.search(_HABIT + '|常', habit) or choice.startswith(('喜欢','偏爱','爱'))
                    if action == '吃' and habit.startswith(('我现在','我如今')):
                        durable = True
                    if (action in ('点','买') or choice == '要' or re.fullmatch('[多少]?[放撒加]', choice)) and not durable:
                        continue
                    if action == '点' and base == '餐':
                        base = '点餐'
                    if re.fullmatch(_LEVEL, option) and (beverage or base in ('外卖', '点餐') or _ingredient(base)):
                        if beverage and not (_DRINK.search(base) or _DRINK_TEMP.fullmatch(base)):
                            continue
                        option = option[-1]
                    elif beverage:
                        if base in ('东西','饮料','饮品'):
                            base = '饮品'
                        elif not (_DRINK_TEMP.fullmatch(base) or _ingredient(base, '喝')):
                            continue
                        if not (_DRINK_OPTION.fullmatch(option) or
                                _ingredient(option, culinary_context=option.endswith(('粉','碎','末','粒','蓉','蜜','酱')))):
                            continue
                        if option.endswith(('糖','冰','因')) or (option.endswith('奶') and choice.startswith('只')):
                            option = option[-1]
                    elif action != '吃' or not _ingredient(option, culinary_context=True):
                        continue
                    elif not (_food_topic(base) or _ingredient(base, culinary_context=_ingredient(option))):
                        continue
                    if durable and action == '吃':
                        dish = base
                    key = base + ':' + option
                    self.record(key, clause, False)
                    recorded.add(key)
                    continue
                match = _FACT.fullmatch(clause)
                own = bool(match and not _OTHER.search(clause))
                if not own:
                    continue
                verb, item, end, taste, diet = match.groups()
                if diet or item in ('素','纯素','全素','素食') and verb in ('吃','只吃'):
                    recorded.add('素')
                    self.record('素', clause, False)
                    continue
                if (verb == '对') != (end in ('过敏','严重过敏')):
                    continue
                if taste:
                    # A new spice level replaces the old one, not other foods.
                    field = '辣' if taste.endswith('辣') else taste
                    recorded.add(field)
                    self.record(field, clause, False)
                    continue
                # Split only the object. Each item retains its own negation and
                # can later be corrected or removed without affecting siblings.
                for name in _ITEM_LIST.split(item):
                    key = name.removesuffix('馅儿').removesuffix('馅')
                    if not _ingredient(key, verb, culinary_context='忌口' in verb):
                        continue
                    phrase = clause[:match.start('item')] + name + clause[match.end('item'):]
                    if verb == '吃' and key != '素' and end != '了' and '现在' not in clause:
                        continue
                    recorded.add(key)
                    lifted = verb == '吃' or verb.startswith(('能','可以','开始'))
                    self.record(key, phrase, lifted)

        for key in recorded:
            self.last_thread[key] = thread
        self.last_thread = {key: owner for key, owner in self.last_thread.items()
                            if key in self._state}

    def _restrictions(self):
        return {key for key, fact in self._state.items() if _RESTRICTION.search(fact.text + fact.previous)}

    def revoke(self, sentence, previous=()):
        keys = set(self._state)
        mentioned = _named_fields(sentence, keys)
        dimension = re.search(r'[辣糖甜](?=度)|[冰盐油](?=量)|(?:微|少|半|低|无|全|去|不加)[糖冰辣盐油]', sentence)
        if dimension:
            field = dimension[0][-1]
            fields = ('甜', '糖') if field == '甜' else (field,)
            self._drop({k for k in keys if k.partition(':')[2] in fields and k.partition(':')[0] in mentioned})
            return
        # Naming a dish and a topping narrows deletion to their intersection.
        named = {k for k in keys if ':' in k and k.partition(':')[0] in mentioned}
        specific = {k for k in named if k.partition(':')[2] in mentioned}
        if named:
            if specific or not re.search(r'(?:加|放|撒|不要)[一-龥]{1,5}(?:的|偏好|记录|删)', sentence):
                self._drop(specific or named)
            return
        targets = {key for key in keys if mentioned.intersection(key.split(':'))}
        if not targets and not questions._QUOTE.search(sentence):
            # A demonstrative after a named, absent fact is not a pointer
            # to the previous turn (which may hold an unrelated preference).
            if assignment := _REASSIGN.search(sentence):
                subject = re.split('[，,]', sentence[:assignment.start()])[-1].removesuffix('的')
                if re.search(r'[吃喝碰]', subject) or _ingredient(subject):
                    return
            ref = _PREVIOUS.search(sentence)
            if ref and re.fullmatch(r'[这那]一?[条项句]', ref[0]) and not _POINTER.fullmatch(sentence):
                return
            if ref or _reassigned(sentence):
                targets = previous
            # A named preference that does not exist cannot authorize a reset.
            elif re.search(r'(?:^|我的?|以前的|之前的|全部|所有|删掉|删除|清除|清空|撤销|忘掉|忘记|用|参考|把|' + _RETIRE + r')'
                           r'(?:饮食(?:偏好|习惯)?|食物|忌口|口味|偏好)(?!偏好|习惯|里|中|关于)|(?:所有|全部)记忆', sentence):
                if '忌口' in sentence and not re.search(r'饮食偏好|口味|所有记忆|全部记忆', sentence):
                    targets = self._restrictions()
                else:
                    targets = keys
        if _NO_USE.search(sentence) and not re.search(r'删|清除|忘掉|忘记|撤回|抹掉', sentence):
            self._disable(self._state.keys() & targets)
        else:
            self._drop(targets)

    def _disable(self, targets):
        for key in targets:
            self._state[key] = replace(self._state[key], usable=False)

    def _drop(self, targets):
        for key in targets:
            self._state.pop(key, None)

    def record(self, key, clause, lifted):
        if self.sequence is not None and self.sequence <= self.withdrawn_fields.get(key, -1):
            return
        previous = self._state.pop(key, None)
        old = ''
        if previous and previous.usable:
            old = previous.text if previous.text != clause else previous.previous
        self._state[key] = Fact(clause, lifted, old)
        if len(self._state) > 12:
            self._state.pop(next(iter(self._state)))
