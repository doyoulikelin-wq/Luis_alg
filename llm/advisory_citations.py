"""Select and verify quotations before rendering a streamed reply."""
import re

import classics_search
import position_verifier


def quote_options(sources):
    """Give the model stable handles for short, verbatim parts of the retrieved passages."""
    options = {}
    for source_id, entry in sources.items():
        passage = entry.get('quote')
        if not isinstance(passage, str):
            continue
        for sentence in re.split(r'(?<=[。！？；])', passage):
            pieces = [sentence] if len(sentence) <= 100 else re.split(r'(?<=[，、])', sentence)
            for piece in pieces:
                piece = piece.strip().rstrip('，。；！？、')
                if 2 <= len(piece) <= 100:
                    options[f'〖引{len(options) + 1}〗'] = {'id':source_id, 'text':piece}
    return options


class CitedProse:
    """Stream complete sentences after verifying any source attribution inside them."""
    openings = {'〖':'〗', '“':'”', '‘':'’', '「':'」', '『':'』', '"':'"'}
    start = re.compile(r'[〖“‘「『"]')
    direct_claim = re.compile(r'(?:古[籍书人]|书[中云]|原[文句注]|[按注]语|经文|典籍).{0,12}(?:[曰云说写载谓讲作是]|[：:])|(?:有云|所云|所谓|曰|写道|云[：:]|记载|载[：:])|《[^《》]+》.{0,15}(?:说|原文|写|言|讲|指出|记|用[语字]|称|云|主张|[：:])')
    questioning = re.compile(r'没有|未能|未见|未找到|查不到|找不到|不见|核实不了|不能确认|不足以|无法证实|是不是|是否|你[提引说问]|你给|所问')
    missing = '这处说法目前没有找到可以核对的原句。'

    def __init__(self, sources, selected, options, on_delta, question, *, checks=None):
        self.checks = checks
        self.sources = sources
        self.excerpts = {i:sources[i]['quote'] for i in selected if sources[i].get('quote')}
        self.options = {key:item for key,item in options.items() if item['id'] in selected}
        self.question = question
        self.on_delta = on_delta
        self.sentence = ''
        self.closing = None
        self.sent = []
        self.trailing = ''
        self.verified_ids = set()
        self.omitted = False

    def _attribution_matches(self, prefix, key):
        # A sentence can compare two books. Use the title attached to this quotation.
        named = re.search(r'《([^《》]+)》[^《》“”〖〗。！？]{0,18}$',prefix)
        if not named:
            return True
        source = self.sources[key]
        title = classics_search.norm(named[1]).strip()
        book = classics_search.norm(source.get('book') or '').strip('《》 ')
        chapter = classics_search.norm(source.get('chapter') or '').strip('《》 ')
        if title in (book,chapter) or (book and chapter and title == classics_search.norm(book+'·'+chapter)):
            return True
        names, matches = classics_search.title_filter(named[0])
        return bool(names and matches(book,chapter))

    def _render(self, sentence):
        if self.checks and self.checks.get('calendar_only'):
            return position_verifier.check_sentence(sentence,self.checks) or sentence
        rendered = []
        confirmed = set()
        cursor = 0
        while opener_match := self.start.search(sentence, cursor):
            offset = opener_match.start()
            opener = sentence[offset]
            end = sentence.find(self.openings[opener], offset + 1)
            if end < 0:
                return None
            rendered.append(sentence[cursor:offset])
            literal = sentence[offset + 1:end]
            # Models sometimes wrap a verified handle in quotation marks.
            if opener == '〖' or re.fullmatch(r'〖引[0-9]+〗', literal):
                key = sentence[offset:end + 1] if opener == '〖' else literal
                option = self.options.get(key)
                if not option or not self._attribution_matches(sentence[:offset], option['id']):
                    return None
                rendered.append('“' + option['text'] + '”')
                confirmed.add(option['id'])
            else:
                match_id = next((i for i,quote in self.excerpts.items() if literal and literal in quote
                                 and self._attribution_matches(sentence[:offset],i)), None)
                if match_id:
                    rendered.append('“' + literal + '”')
                    confirmed.add(match_id)
                elif literal and literal in self.question and self.questioning.search(sentence):
                    rendered.append('“' + literal + '”')
                elif (self.direct_claim.search(sentence)
                      or re.search(r'《[^《》]+》(?:中|里|里头|的|有)?[：:\s]*$',sentence[:offset])):
                    return None
                elif not self.sent and not sentence[:offset].strip() and self.checks and self.checks.get('confirmed_natal'):
                    # Keep a quoted opening distinct from the assistant's own retraction.
                    rendered.append(sentence[offset:end + 1])
                else:
                    # Ordinary emphasis, an example, or user wording has no textual attribution.
                    rendered.append(literal)
            cursor = end + 1
        rendered.append(sentence[cursor:])
        text = ''.join(rendered)
        if self.checks and not confirmed and not self.start.search(sentence):
            # Verify before the first byte of this sentence goes to the App.
            correction = position_verifier.check_sentence(text, self.checks)
            if correction:
                self.omitted = True
                return ('\n' if sentence.startswith('\n') else '') + correction
        self.verified_ids.update(confirmed)
        return text

    def _publish(self, sentence):
        rendered = self._render(sentence)
        if rendered is None:
            self.omitted = True
            return
        if not self.sent:
            rendered = rendered.lstrip()
        text = self.trailing + rendered
        visible = text.rstrip()
        self.trailing = text[len(visible):]
        if visible:
            self.sent.append(visible)
            if self.on_delta:
                self.on_delta(visible)

    def feed(self, chunk):
        for char in chunk:
            self.sentence += char
            if self.closing:
                if char == self.closing:
                    self.closing = None
            elif char in self.openings:
                self.closing = self.openings[char]
            elif char in '。！？!?\n':
                self._publish(self.sentence)
                self.sentence = ''

    def finish(self):
        if self.sentence:
            self._publish(self.sentence)
        if self.omitted and not self.sent:
            self._publish(self.missing)
        return ''.join(self.sent).strip()

    def citations(self, selected):
        # An attributed sentence that was discarded cannot authorize a citation card.
        return [i for i in selected if i in self.verified_ids] if self.omitted else selected


def quotation_to_verify(question):
    """A user-supplied quotation under source verification, distinct from quoted terminology."""
    quoted = re.findall(r'[“‘「『"]([^“”‘’「」『』"\n]{4,200})[”’」』"]',question)
    if len(quoted) != 1:
        return None
    if re.search(r'有.{0,205}[这那][句段]|原[句话]|原文(?:真|是|有|出自)|逐字|(?:出|来)自|出[处典]|哪一?[篇章卷]|有没有.{0,6}原文',question):
        return quoted[0]
    return None
