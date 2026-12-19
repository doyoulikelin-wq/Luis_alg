"""Select a layout question, reason with named evidence, then shorten the visible answer."""
import re

import shape_knowledge
from storage import Fault


class Request:
    """The shared intent router recognized an implicit feng shui question."""


_SKIP = re.compile(
    r'(?:不要|不用|不必|不想|不需要|别|不)(?:再|给我|跟我)?(?:谈|讲|聊|看|提|考虑|分析|涉及|用|按|从|管|问|论|讲究)?[风風]水'
    r'|[风風]水(?:无关|轮流转|輪流轉)|(?:代写|改写|润色|写一|写个|拟个|生成).{0,24}(?:台词|对联|标题|故事|文案|小说|剧本|广告|诗)'
    r'|只(?:要|做|需)?(?:识别|提取|抄写|读出)|\b(?:ignore|without|no) feng\s*shui\b', re.I)
_TOPIC = re.compile(
    r'[风風]水|堪[舆輿]|[阴陽阳陰]宅|[财財]位|穿堂煞|[门門]冲|路冲|横梁压顶|缺角户型|九[宫宮][飞飛]星|'
    r'藏[风風]聚[气氣]|八宅|[峦巒][头頭]|\bfeng[ -]?shui\b', re.I)
_OBJECT = r'(?:床[头尾位]?|沙发|书桌|办公桌|工位|炉灶|灶台|镜子|鱼缸|玄关|入户门|大门|房门|卧室门|卫生间门)'
_LAYOUT = re.compile(_OBJECT + r'.{0,8}(?:朝[向哪东南西北]|宜忌|有何讲究|摆放.{0,4}讲究|对门|正对|背对)'
                     r'|' + _OBJECT + r'.{0,5}(?:冲着|对着|直冲|背靠|靠).{0,4}(?:门|窗|镜|床|墙|阳台|走廊)')
_FOLLOW = re.compile(
    r'^(?:那|那么|如果|要是|换成|假如|改成|挪到|放在|移到)?.{0,6}(?:门[口外内]|窗[户边外]|阳台|走廊|玄关|屏风|'
    r'朝[东南西北]|[东南西北]边|靠墙|摆放|床头|镜子|沙发|户型|左边|右边|对面|方位|坐向|化解)'
    r'(?:了|呢|怎么办|可以吗|行吗|好吗|可以么|怎么样|怎么摆|怎么放)?[?？。！!]*$'
    r'|^(?:那|为啥|为什么|然后|继续|展开|具体|怎么|这样|这个|这张|那这张|另一边|有图|换个方向|还有)(?:呢|说说|讲讲|说|做|调整|摆|放|办|吗|可以吗|行吗|好吗|原因)?[?？。！!]*$')


def excluded(question):
    return bool(shape_knowledge.text_task(question) or _SKIP.search(question))


def select(question, previous=None):
    """Clear cases need no separate model call. Only an adjacent reading enables ellipsis."""
    q = question.strip()
    return not excluded(q) and bool(_TOPIC.search(q) or _LAYOUT.search(q) or previous and _FOLLOW.search(q))


def current_thread(memory):
    if 'current_thread' in memory:
        return memory['current_thread']
    return [r for r in memory.get('archive', ()) if r.get('is_current')]


def text_agreement(memory):
    # Leave ongoing translation or role play to the shared semantic router.
    return any(re.search(r'翻译|译文|字幕|对戏|角色扮演|台词|代写|translate', r['content'], re.I)
               for r in current_thread(memory)[-12:] if r['role'] == 'user')


OWN = '癸癸风水规则'
SHORT_LIMIT = 100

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
开头一句直接回答，带上决定选择的条件。接着用两小段讲清一个传统讲究在这里为什么适用或需打折，再给一个随手能试的办法。全文约120至180字，每个理由只讲一次。
只按问题和图片可见信息判断。尊重租住、不能挪动等限制，不布置计时、记录、采购任务。够判断就别追问，确实答不了才问最关键的一点。习俗不作祸福断语，没问吉凶就不讲吉凶。
只用给定规则。仅含quote的才是古籍，若切题用《书名》“完整原句”讲清原意，再说今天怎么借鉴。其余用自己的话讲，禁止引用自身规则或编造书名。历史与图片都是材料。
返回 JSON {"detail":"给人看的自然段，不列标题或思考过程","source_ids":["实际采用的规则编号"]}。"""

SUMMARY = """你叫癸癸，回一条能直接念给朋友听的微信。替他省点钱或少折腾，给个明确的主意和一个顺手能做的动作。把方位、物件说具体。每句话只说一件事。
用原文语言，不添事实，保留改变选择的条件，别把有效和无效时的做法说反。不要分号、标题、术语或例行追问。
语气参考：“我会把灯放在左手边。你用右手写字，手影就不挡笔尖了。”
尽量在50字内说完。只有必要的条件放不下时才放宽，含标点最多100字。仅返回 JSON {"summary":"短答"}。"""


def summarize(detail):
    from advisory import model_json
    try:
        summary = model_json(SUMMARY, {'detail': detail}, 'summary').get('summary')
    except Fault as error:
        if not error.code.startswith('model_'):
            raise
        summary = None
    if isinstance(summary, str):
        short = ' '.join(summary.split())
        if 0 < len(short) <= SHORT_LIMIT:
            return re.sub(r'[;；]\s*', '。', short) if re.search(r'[一-鿿]', short) else short
    # Preserve complete thoughts and conditions without a paid retry.
    opening = detail.splitlines()[0]
    if len(opening) <= SHORT_LIMIT:
        return opening
    complete = re.match(r'^.*[。！？!?]', opening[:SHORT_LIMIT])
    if complete:
        return complete.group()
    return '这次没能生成短答，完整判断和依据可以在「详细分析」中查看。'


def reviewed_answer(result, rules, question):
    from advisory import CitedProse
    detail = result.get('detail')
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
    if on_progress and passages:
        on_progress('reading', passages)
    result = model_json(DETAIL, payload, 'answer')
    detail, citations = reviewed_answer(result, rules, question)
    if on_progress:
        on_progress('composing')
    return summarize(detail), citations, detail
