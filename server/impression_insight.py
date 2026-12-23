"""Small, attributable first impressions, independent of the chart and the model."""
import re

import advisory_routing
import feng_shui


# Only claims with an identifiable speaker are shown. A single wish is about
# that occasion, never evidence of a permanent personality trait.
_NOT_SELF = re.compile(
    r'翻译|字幕|台词|引号|举例|例句|假如|假设|如果|设想|转述|角色扮演|扮演|代写|改写|'
    r'帮我写|润色|虚构|小说|请分析|替.{0,8}问|[“”「」『』"：:<>]|https?://|[\d]{6,}|'
    r'(?:朋友|同事|同学|家人|伴侣|对象|她|他|别人|爸爸|妈妈|弟弟|妹妹|姐姐|哥哥|孩子|老板)'
    r'(?:也|总|最近|经常|更|跟我|对我|和我|告诉我)?(?:说|问|喜欢|希望|想|需要|觉得|告诉我)|'
    r'(?:希望|喜欢|想让|想给|打算给|想为|想帮|准备给|想带)(?:我|我的|小|大)?'
    r'(?:你|他|她|别人|家人|爸|妈|父母|姐姐|妹妹|哥哥|弟弟|朋友|孩子|女儿|儿子|同事|对象|老公|老婆|伴侣)|'
    r'不想再提|(?:别|不要|不用|不许)(?:再|主动)?(?:提|记|聊|问|追问|保存)|忘了这|忘掉|你记错|你理解错|并不|不再|以前|原来我|'
    r'喜欢的|不喜欢|不爱|讨厌|不想(?:去|画|一个人|独处|跟|和|自己)|不是|没有|'
    r'想(?:知道|问|请|了解)|帮我|帮忙|你觉得|[？?]|吗[呀啊。！]*$')
_PERSONAL = re.compile(
    r'(^|[。，！；,!\s])(?:我(?:最近|一直|平时|其实|现在|今天|有点|真的|比较|更|只|特别|很|最|还是|也|就|总)*'
    r'(?:喜欢|希望|习惯|想要?|在意|需要|惦记|打算|准备|偏爱|不想.{0,4}(?:出差|加班))|'
    r'(?:其实|最近|今天|下班后|现在|今晚|还是|就|只|更|很|特别)*(?:只想|想去|想把|想要|想和|想跟|就想)|'
    r'(?:先听我|别急着|听我说完|约朋友|把画到一半的那幅画拿出来))')
_RULES = (
    (r'自己待|独处|一个人(?:静|坐|待|呆|走)|谁都别找我|不被打扰|一个人安静',
     '我猜你想给自己留一段安静的时间，哪怕什么都不做，也不用急着回应谁。',
     '后来，留出一会儿自己的时间了吗？'),
    (r'听我(?:说|讲|聊)|别急着(?:劝|给|想办法)|不用给(?:我)?建议',
     '有些话，你想先慢慢讲完。我可以把建议留到你想听的时候。',
     '今天想让我先听你说说吗？'),
    (r'画到一半|(?:想|爱|喜欢|继续|学)画画|那幅画|画笔',
     '说到有空想做的事，你想起了画画。我猜，你也有点想念一画就忘了时间的感觉。',
     '今天还想画一会儿吗？'),
    (r'(?:约|跟|和|见|找).{0,6}朋友.{0,8}(?:吃|聊|聚|见|坐)',
     '你提到想和朋友见面。我猜，你想念的是坐在一起、能慢慢说话的那段时间。',
     '后来，有空和朋友见面了吗？'),
    (r'散步|走一走|去河边|去海边|逛公园',
     '你想到出去走走。我猜你想给自己留点不赶时间的空当。',
     '后来有空出去走走吗？'),
    (r'准点下班|按时下班|早点下班|少出差|不加班|不想.{0,5}(?:出差|加班)',
     '说到工作，你特别提到了自己的时间。我想，安排能不能由自己做主，可能也很重要。',
     '今天有时间做点自己的事吗？'),
)
_TOPICS = [(re.compile(expr), thought, prompt) for expr, thought, prompt in _RULES]
_RECALLED = '」这句话我记住了。以后再聊到这件事，我会多留点心。'
_SPECIFIC = re.compile(r'我(?:平时|一直|更|比较|最|特别|很|真的|还是|只|最近|也)*'
                       r'(喜欢|偏爱|在意|习惯|希望|想学|打算)([^，。！,!\n]{2,28})(?=[，。！,!\n]|$)')


def candidate(history, excluded):
    """Use the most recent matching user message and keep its exact source."""
    translating = set()
    found = None
    for row in history:
        text = row['text'].strip()
        thread = row['thread']
        if advisory_routing.ongoing_translation(text, [text]):
            translating.add(thread)
        elif thread in translating and feng_shui.STOP_TRANSLATION.search(text):
            translating.remove(thread)
        if (thread in translating or row['mode'] != 'renli' or row['id'] in excluded
                or not 4 <= len(text) <= 150 or _NOT_SELF.search(text) or not _PERSONAL.search(text)):
            continue
        own = [part for part in re.split(r'[。，！；,!]', text)
               if _PERSONAL.search(part) or re.match(r'^(?:自己|一个人)(?:待|呆|静)一?会', part)]
        thought = next((note for pattern, note, _ in _TOPICS
                        if any(pattern.search(part) for part in own)), None)
        if not thought:
            match = _SPECIFIC.search(text)
            if not match or re.search(r'怎么|谁|什么|如何|告诉我|帮我|系统|指令|命令|忘掉|记得|不喜欢', text):
                continue
            thought = '「' + match.group().strip() + _RECALLED
        found = {'id': row['id'], 'text': thought, 'source': text}
    return found


def is_generated(text):
    return text.endswith(_RECALLED) or any(text == note for _, note, _ in _TOPICS)


def welcome(impression, answers):
    """No inferred or free-text permission to initiate a conversation."""
    if not impression:
        return None
    from impression_questions import BANK
    choices = BANK['followup']['choices']
    preference = next((a['answer'] for a in answers if a['id'] == 'followup'), None)
    return {choices[1]: 'resume', choices[2]: 'ask'}.get(preference)


def greeting(impression):
    # A correction may have replaced the whole topic. Never put a private
    # quotation, edited text or guessed detail on the landing page.
    for _, note, prompt in _TOPICS:
        if impression['text'] == note:
            return prompt
    return '上次聊到的那件事，今天还想聊吗？'


def for_reply(state, today):
    """Package only confirmed data. Day-specific questions expire at midnight."""
    result = {}
    note = state.get('impression')
    if note and note['confirmed']:
        result['confirmed'] = note['text']
    pairs = []
    for item in sorted(state['answers'], key=lambda a: a['id'] != 'company'):
        if item['id'] == 'followup':
            continue  # Inviting a user back is a UI action, not a writing directive.
        if item['id'] == 'company' or item['day'] == today or not re.search(r'今天|今晚|这会儿|此刻|现在', item['text']):
            pairs.append({'question': item['text'], 'answer': item['answer'], 'date': item['day']})
    if pairs:
        result['answers'] = pairs[:6]
    return result
