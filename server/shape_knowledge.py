"""Brief, source-backed answers about the shape model. Personal readings use the selected chart."""
from dataclasses import dataclass
import json
import re
import unicodedata
from pathlib import Path

BOOK = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
TOPICS = BOOK['topics']

# Restrict broad mathematical terms to a question about the chart, or a direct
# follow-up. A user can still talk about an unrelated algorithm after viewing it.
SHAPE = re.compile(r'命[的理运運]?形[状狀]|命[理運运]的形[状狀]|命核|生辰核|五行核|(?:金|木|水|火|土)核|合核|分轨|分軌|吸引子|太一观流|taoniq|命[盘盤](?:星[图圖]|模型)|[命星]图|这(?:个|张|幅)?(?:星图|粒子图|轨迹图|流盘图)|'
                   r'(?:粒子|三维|3d)(?:星图|云图|命盘|命核|轨迹|圖|图)|(?:birth|natal|destiny|bazi|life)[ -]?(?:core|shape|attractor)|shape of (?:my )?(?:life|destiny)')
MATH = re.compile(r'混沌|高[维纬維緯]|降维|降維|维度压缩|符号压缩|主成分分析|\bpca\b|langford|吸引子|rk4|runge.?kutta|lyapunov|attractor|chaos|chaotic|dimension(?:al)? reduction')
METHOD = re.compile(r'算法|演算法|原理|机制|機制|机理|機理|数学|數學|建模|底[层層]|代码|源码|模型参数|公式|方程|积分法|编码|映射|技术实现|背后的逻辑|怎么算|怎么计算|如何计算|怎么(?:做|生成|算|画|绘制|实现|设计|构成|组成|形成|得到|推导|推演|分解|拆分|分合|合成|叠加|推算|变成|来的)|(?:用|拿|靠|通过)什么.{0,12}(?:算|画|推演|生成)|模型是怎么|'
                    r'如何(?:生成|得到|绘制|算|设计|实现|形成|叠加|转换|推导|分解|拆分|压缩|编码)|怎样(?:生成|形成|算|推导|变成)|如何从|怎么从|怎么变成|怎么把|怎样把|何种规则|(?:凭|根据|按)(?:什么|哪些)(?:规则|依据|算|画|生成)|'
                    r'algorithm|mechanism|math(?:ematics|ematical)?|equation|under the hood|how (?:do|does|is|are).{0,55}(?:work|generat|calculat|comput|render|creat|build|form)|encoded')
SCIENCE = re.compile(r'科学|科學|凭什么[？?。! ]*$|证据|證據|验证|实证|证明|被证实|迷信|玄学|骗人|伪科学|凭什么信|凭啥信|准不准|靠谱吗|有依据吗|scientific|evidence|pseudoscience|prove|verified|fake')
CONTEXT = re.compile(r'人生|命运|这(?:个|张|幅|些)?(?:图|圖|模型|轨迹|曲线|算法|亮点|粒子)|这套|这个核|这个形状|刚才的图|它的|[八四]字|四柱|命理|流盘|本命|五行|星图|星圖|this (?:plot|chart|model|curve|shape)')
DECLINE = re.compile(r'(?:别|不(?:要|用|想)|先不|暂不|无需|跳过).{0,6}(?:讲|谈|说|解释|讨论|了解)?.{0,2}(?:算法|原理|技术|模型|方程|混沌|命理)|(?:算法|原理|命理).{0,3}(?:先不谈|先别讲)|(?:skip|ignore|stop discussing) (?:the )?(?:algorithm|model)')
FOLLOWUP = re.compile(r'^(?:那|嗯|好[的啊]?|请|能不能|可以|麻烦|你)?[，, ]*(?:继续|再多说一点|再多讲一点|说详细点|展开(?:讲讲|说说|一下)?|仔细讲讲|具体(?:一点|点|怎么(?:算|做)的?)|详细(?:讲讲|说说)|举个例子|换个说法|凭什么|依据呢|然后呢|为什么|再讲讲|再说说|再解释一下|go on|tell me more|why)[呢吗吧啊呀？?。.!！ ]*$')
MORE_DETAIL = re.compile(r'^(?:那|能不能|能|可以|请|麻烦你?|你能|我想听)?(?:再|更)?(?:详细|具体|通俗|简单)?(?:地)?(?:解释|说|讲|展开|举)(?:得)?(?:个例子|个例|具体些|细一点|详细点|清楚一点|清楚点|一下|下|一点|点|讲|讲讲|说说)?(?:[吗呢吧啊呀了？?。.!！ ]*)$')
PERSONAL = re.compile(r'(?:我|本人|刚才|刚刚|选中|所选|当年|这一年|当时|当前|这次|今年).{0,30}(?:亮|喜用|换工作|调组|哪[一年]|落点)|为什么亮|为何亮|亮的是|为什么是[金木水火土]核|这个亮点|我.{0,12}(?:怎么用|怎么选|该怎么办)')
TOPIC_RULES = (
    ('evidence', SCIENCE),
    ('reproducibility', re.compile(r'同.{0,7}(?:八字|四柱|生辰|生日)|一模一样|复[现現]|固定初|同盘|双胞胎|孪生|随机|random|reproduc|same (?:birth|chart)')),
    ('length', re.compile(r'长度|長度|长短|弧长|路程|寿命|trajectory length|arc length')),
    ('projection', re.compile(r'高[纬维維緯]|压缩|降[维維]|映射.{0,12}三维|三维.{0,12}映射|维度|維度|三[根個个条]轴|坐标轴|投影|主成分分析|\bpca\b|dimension|projection|axes|compression')),
    ('equation', re.compile(r'公式|方程|微分|积分|参数|八参|数学|rk4|runge|langford|equation|parameter|integrat')),
    ('elements', re.compile(r'五行|拆[开分]|分合|分组|合核|粒子.{0,8}(?:数量|多少|密度|疏密|着色|颜色)|[颜顏]色|particle|colou?r|element')),
    ('layers', re.compile(r'流盘|大运|流年|流月|流日|流时|调时|换年|年份|time layer|period|annual')),
    ('chaos', re.compile(r'混沌|吸引子|lyapunov|attractor|chaos|chaotic')),
)
LINK = re.compile(r'连[线接]|箭头|落点|亮核|高亮|谁亮|点亮|核亮|哪.*核.*亮|选.*核|link|highlight')
DIRECT = re.compile(r'怎么来的|由来|是什么|是什么意思|为何是三维|生成过程|背后|从哪来|怎么回事|怎样来的|what is|how it works')
TECH = re.compile(r'我(?:的)?(?:工作|专业|项目|面试)|排序|推荐算法|二叉树|算法题|代码面试|天气模型|天气预报')

@dataclass(frozen=True)
class MechanismRequest:
    topic: str


def text_task(question):
    return bool(re.search(r'(?:请|帮我|能否|只|把|将|给我|^).{0,25}(?:翻译|译成|译为|翻成|只给译文)|(?:改写|润色)(?:这段|这句|以下)|^(?:translate|rewrite|rephrase)\b', question, re.I))


def other_science_question(question):
    # General astronomy or dynamics stays in ordinary chat even when a chart was open.
    other = re.search(r'洛[伦侖仑]兹|lorenz|气象|天气预报|双摆|天文|星座图|星系|恒星|双星|洋流|振荡电路', question, re.I)
    product = re.search(r'命[理运的]?形状|命核|生辰核|五行核|太一观流|八字|四柱|流盘|癸癸.{0,3}(?:模型|星图|用的)|natal core|bazi', question, re.I)
    return bool(other and not product)


def classify(question, *, previous_mechanism=False, in_shape_context=False, personal_reading=False):
    """Return a billable explanation topic, or None for a personal/ordinary chat turn."""
    q = unicodedata.normalize('NFKC', question or '').lower().strip()
    if not q or DECLINE.search(q) or text_task(q) or other_science_question(q):
        return None
    named = bool(SHAPE.search(q))
    technical = bool(METHOD.search(q))
    science = bool(SCIENCE.search(q))
    math = bool(MATH.search(q))
    # “这张图是什么意思” with a verified selection is a personal reading.
    # Keep actual questions about the method on the shared explanation budget.
    if personal_reading and not (technical or science or math or
                                 re.search(r'长短|长度|弧长|粒子.{0,7}(?:多少|疏密)|同八字|同一八字|双胞胎|为何是三维|生成过程|背后', q)):
        return None
    in_context = previous_mechanism or in_shape_context
    if not (technical or science) and re.search(r'我的(?:这张)?(?:命核|星图|吸引子|命的形状).{0,6}(?:颜色|亮|运势|喜|是什么五行)|(?:怎么|如何|怎样)(?:打开|返回|旋转|放大|暂停|切换|拖动|缩放)', q):
        return None
    if not named and TECH.search(q):
        return None
    if not technical and PERSONAL.search(q) and not science:
        return None
    deictic = bool(re.search(r'这[个张套种组]|那[个套种组]|^它|它的|刚才(?:那个|说的)|你说的|上面(?:那|的)|this (?:model|chart|method)|how does it', q))
    short_followup = bool(FOLLOWUP.fullmatch(q) or MORE_DETAIL.fullmatch(q))
    # Explicit subject changes end a mechanism follow-up, even in a quoted chart.
    other_subject = re.search(r'日主|喜用|取用|身[强弱]|算命|排盘|生活|工作|事业|星座|推荐算法|天气', q)
    if other_subject and not (named or math) and not re.search(r'轨迹|粒子|命核|三维', q):
        return None
    standalone_method = re.fullmatch(r'(?:那|具体|请问|请|再)?(?:它是)?(?:怎么算的|怎么计算的|用什么算法|依据是什么|怎么生成的|什么原理|算法原理|底层算法|具体算法|能展开吗|讲下原理|怎么推导的)[呢吗呀啊？?。! ]*', q)
    short_challenge = re.fullmatch(r'(?:那|这|它)?(?:有(?:什么)?(?:科学)?(?:依据|证据)|真的?靠谱吗|准不准|能证明吗|科学吗|怎么验证)[呢吗呀啊？?。! ]*', q)
    related_followup = (in_shape_context and technical) or (in_context and (
        deictic or short_followup or standalone_method or short_challenge or math))
    encoded_bazi = re.search(r'八字.{0,16}(?:粒子|轨迹|曲线|三维)|(?:粒子|轨迹|曲线|三维).{0,16}八字|流盘.{0,8}(?:轨迹|形状|驱动)', q)
    direct = bool(DIRECT.search(q))
    subject = named or (math and CONTEXT.search(q)) or encoded_bazi or related_followup
    intent = technical or science or math or direct or (related_followup and (short_followup or standalone_method))
    if not intent and named:
        intent = re.search(r'长度|长短|代表什么|粒子.{0,7}(?:多少|疏密)|同八字|同一八字|双胞胎', q)
    if not subject or not intent:
        return None
    if science:
        return 'evidence'
    if LINK.search(q) and technical:
        return 'link'
    for topic, pattern in TOPIC_RULES:
        if pattern.search(q):
            return topic
    if short_followup and isinstance(previous_mechanism, str) and previous_mechanism in TOPICS:
        return previous_mechanism
    return 'overview'


def explain(topic, question, *, version=None):
    entry = TOPICS[topic]
    q = unicodedata.normalize('NFKC', question).lower().strip()
    illustration = (re.search(r'举.{0,3}例|举例|打个比方|example|换个说法', q)
                    or FOLLOWUP.fullmatch(q) or MORE_DETAIL.fullmatch(q))
    answer = entry['example'] if illustration else entry['answer']
    if topic=='elements' and version==1:
        return entry['legacy_example'] if illustration else entry['legacy_answer']
    if topic == 'equation' and re.search(r'公式|方程|写出|列出|equation|formula', question, re.I):
        answer += '\n\n' + entry['formula']
    if topic == 'evidence' and re.search(r'道家|道德经|老子|迷信|玄学|骗人|伪科学|pseudoscience', question, re.I):
        answer += '\n\n' + entry['classic']
    if topic == 'projection' and re.search(r'PCA|主成分|实测数据|训练', question, re.I):
        answer += '当前程序直接按规则设参、求解三维轨迹，没有对人生观测样本做主成分分析。'
    return answer
