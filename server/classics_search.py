"""Build a private, read-only search database from the project's source-checked classics."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

DEFAULT_DB = '/etc/example-app/classics.sqlite3'
SOURCE_KINDS = {'classical_primary_body', 'classical_commentary'}
VERIFIED = {'exact_pinned_pdf_excerpt_visually_verified',
            'exact_pinned_page_image_excerpt_visually_verified', 'archived_source_and_excerpt_hash_verified'}
LOCATION = re.compile(r'服务器|电子(?:版|工作录文|录文|原行)|第\s*\d+\s*[页行]|https?://|[-_]L\d+')
ORIGINAL_LINE = re.compile(r'^(?:(?:[A-Z\d-]+[｜|])|(?:\[[A-Z\d-]+\]\s+))?L(\d+)(?:[｜|]|:\s*)(.+)$')
# Normalise only the search copy. A quotation always retains the source's exact characters.
VARIANTS = dict(zip(
    '論詮會鑑寶窮闡微從財傷殺煞氣陰陽幹剋尅輕強學體勢祿刦綬劫應雜敗變運時節與衝沖為爲專貴賤庫純濕燥凍熱調候發順發洩潤權歲時註當印長無畧虛實主承載輔萬養類絕見歸據書離無潤結業餘臨根官輕燥祿覺濁濁弱長順兩總裏戰盤',
    '论诠会鉴宝穷阐微从财伤杀杀气阴阳干克克轻强学体势禄劫绶劫应杂败变运时节与冲冲为为专贵贱库纯湿燥冻热调候发顺发泄润权岁时注当印长无略虚实主承载辅万养类绝见归据书离无润结业余临根官轻燥禄觉浊浊弱长顺两总里战盘'))
TRANS = str.maketrans(VARIANTS)
BOOK_NAMES = ('子平真诠', '穷通宝鉴', '三命通会', '滴天髓')
SUBJECTS = set("""月令 用神 喜用 喜神 忌神 相神 格局 日主 日干 五行 十神 阴阳 天干 地支 刑冲 合会 生克 旺衰 强弱 身强 身弱 得令 得时 失时 当令 通根 根气 藏干 透干 透出 天透地藏 得地 扶抑 调候 气候 寒暖 燥湿 食神 伤官 官杀 七杀 偏官 正官 财星 印星 印绶 枭神 比肩 劫财 建禄 月劫 阳刃 羊刃 偏财 正财 正印 偏印 食伤 财官 官印 财印 官格 食神生财 食神制杀 伤官见官 伤官配印 伤官佩印 身旺 财多身弱 成格 破格 成败 救应 从格 从强 从弱 从财 化气 大运 流年 流月 流日 流时 取运 顺用 逆用 旺相休囚 木火通明 金白水清 稼穑 曲直 炎上 润下 从革 子月 寅月 甲木 乙木 丙火 丁火 戊土 己土 庚金 辛金 壬水 癸水 三合 六合 六冲 刑冲会合 六亲 生旺 强根 弱根 寒木向阳 滴天髓 从象 月支 冬土 春木 十二长生 地支藏干""".split())
RELATED = {'调候': ('气候',), '食神制杀': ('杀用食制', '用食制', '食制杀'), '七杀': ('偏官',),
           '羊刃': ('阳刃',), '日主': ('日元',), '透干': ('透出',)}
STOP = re.compile(r'举个反例|条件|有何不同|是什么|是什么意思|怎么理解|为什么|有没有|能不能|告诉我|如何|请问|怎么|什么|请你|请用|引用|原文|古籍|典籍|经典|依据|解释|分析|详细|区别|对比|之间|出处|说说|而且|对照|例子|一句|这个|那个|可以|是否|一下|哪些|以及|请|的|与|和|及|在|吗|呢|了')
PRIVATE_NOTE = re.compile(r'〖[^〖〗]*〗|〈[^〈〉]*〉|【[^【】]*】|〔[^〔〕]*〕|\[[^\[\]]*\]')


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def norm(text):
    return unicodedata.normalize('NFKC', text).translate(TRANS).casefold()


def clean_chapter(value):
    if not isinstance(value, str) or LOCATION.search(value):
        return ''
    return re.sub(r'[（(]续页[）)]', '', value).strip()


def verified_excerpt(row):
    """Validate a GX excerpt, independent of any per-chart proof binding."""
    book = row.get('title') or row.get('book')
    chapter = clean_chapter(row.get('section'))
    quote = row.get('quote')
    kind = row.get('source_kind')
    if not isinstance(book, str) or not book.strip() or LOCATION.search(book) or not chapter:
        return None
    if kind not in SOURCE_KINDS or row.get('verification_status') not in VERIFIED:
        return None
    if not isinstance(quote, str) or not quote.strip() or digest(quote) != row.get('quote_sha256'):
        return None
    return dict(book=book.strip(), chapter=chapter, quote=quote, scope=row.get('support_scope') or '',
                source_kind=kind)


def gx_rows(seed_path, universal_path):
    seed = json.loads(Path(seed_path).read_text(encoding='utf-8'))
    sources = {s['source_id']: s for s in seed['sources']}
    linked = {e['passage_id'] for e in seed['rule_passages'] if e['support_kind'] == 'method_basis'}
    for row in seed['passages']:
        source = sources[row['source_id']]
        if source['source_kind'] not in SOURCE_KINDS or row['passage_id'] not in linked:
            continue
        record = verified_excerpt(dict(row, title=source['title']))
        if not record or row.get('source_kind') != source['source_kind']:
            raise ValueError('Invalid classical evidence: ' + row['passage_id'])
        yield row['passage_id'], record, ''
    pack = json.loads(Path(universal_path).read_text(encoding='utf-8'))
    for cell, groups in pack['cells'].items():
        for row in groups['classical_citations'] + groups['source_context']:
            record = verified_excerpt(row)
            if not record:
                raise ValueError('Invalid GX excerpt: ' + row['passage_id'])
            key = 'gx-' + row['passage_id'] + '-' + row['quote_sha256'][:16] + '-' + cell
            yield key, record, cell[0] + '日' + cell[1] + '月'


def numbered_lines(raw):
    lines = iter(raw.decode('utf-8-sig').splitlines())
    for line in lines:
        # Some archived transcriptions place the locator on the preceding line.
        separate = re.fullmatch(r'Z\d+-P\d+｜网页L(\d+)', line)
        if not separate:
            separate = re.fullmatch(r'L(\d+)｜(?:U013S0[23]-P[A-Za-z0-9/-]+|篇题/表头/引语标识|纯篇题/卷尾)', line)
        if separate:
            yield separate[1], next(lines, '').strip()
        else:
            match = ORIGINAL_LINE.fullmatch(line)
            if match:
                yield match[1], match[2].strip()

def corpus_rows(root):
    root = Path(root)
    manifest = json.loads((root / '02_AI可读原文/三书汇编来源清单.json').read_text(encoding='utf-8'))
    for book_data in manifest['books']:
        book = book_data['name'].split('_')[0]
        if book not in BOOK_NAMES:
            continue
        for item in book_data['sources']:
            relative = item['sourcePath']
            path = root / '04_既有研究成果' / relative if relative else root / item['derivedPath']
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != item['sha256']:
                raise ValueError('Private transcription differs from manifest: ' + path.name)
            title = item['title']
            chapter = re.sub(r'^第\d+篇\s*', '', title)
            if re.fullmatch(r'卷\d+', chapter):
                chapter = '卷' + ('一 二 三 四 五 六 七 八 九 十 十一 十二'.split()[int(chapter[1:]) - 1])
            if title in ('四库提要', '金性无题总论', '十干分论导语'):
                continue
            if '保留' in title:
                chapter = ''
            volume = chapter
            next_chapter = ''
            for line_number, content in numbered_lines(raw):
                if content.startswith('### '):
                    chapter = content[4:].strip()
                    continue
                # Other, unmarked headings can intervene. Name a subsection only for the
                # first line directly after its explicit heading; the volume alone is certain beyond it.
                if book == '三命通会':
                    chapter, next_chapter = next_chapter or volume, ''
                    if re.fullmatch(r'論[\u3400-\u9fff]{1,13}', content):
                        next_chapter = volume + '·' + content
                        continue
                if not chapter or not clean_chapter(chapter) or re.search(r'时日月年|\[圖|代字|□|�|按[：:]|校[：:]', content[:6]):
                    continue
                # Keep only contiguous text outside notes; never splice two sides of a note.
                for index, fragment in enumerate(PRIVATE_NOTE.split(content)):
                    if index:
                        fragment = re.sub(r'^[^。；！？]{0,4}[。；！？]', '', fragment)
                    if re.search(r'[〖〗〈〉【】〔〕\[\]{}（）|#]|[A-Za-z]|图代字|原字疑', fragment):
                        continue
                    if len(re.findall(r'[\u3400-\u9fff]', fragment)) < 12:
                        continue
                    identity = f'tx-{item["sha256"][:12]}-{line_number}-{index}'
                    yield identity, dict(book=book, chapter=chapter, quote=fragment.strip(),
                        scope='所载章节的工作录文。用于解释原文义理，个盘须另据排盘。', source_kind='classical_primary_body'), ''


def build_database(seed, universal, output, corpus_root=None):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=output.parent, prefix='.classics-', suffix='.sqlite3')
    os.close(fd)
    counts = Counter()
    try:
        with closing(sqlite3.connect(name)) as con:
            con.execute('''CREATE TABLE passages(id TEXT PRIMARY KEY, book TEXT NOT NULL, chapter TEXT NOT NULL,
                quote TEXT NOT NULL, scope TEXT NOT NULL, source_kind TEXT NOT NULL, sha TEXT NOT NULL,
                heading TEXT NOT NULL, lookup TEXT NOT NULL)''')
            streams = [gx_rows(seed, universal)]
            if corpus_root:
                streams.append(corpus_rows(corpus_root))
            for stream in streams:
                for key, r, tags in stream:
                    heading = norm(r['chapter'] + ' ' + tags)
                    scope = r['scope'] if not key.startswith(('tx-', 'gx-')) else ''
                    values = (key, r['book'], r['chapter'], r['quote'], r['scope'], r['source_kind'],
                              digest(r['quote']), heading, norm(r['quote'] + ' ' + scope))
                    con.execute('INSERT INTO passages VALUES(?,?,?,?,?,?,?,?,?)', values)
                    counts[r['book']] += 1
            con.commit()
        os.replace(name, output)
    finally:
        Path(name).unlink(missing_ok=True)
    return counts


STEM_ELEMENT = r'(?:甲木|乙木|丙火|丁火|戊土|己土|庚金|辛金|壬水|癸水)'


def seasonal_subject(query):
    # Anchor to the subject around “生于/在/的”; a second stem may be the proposed remedy.
    seasons = set(re.findall(r'[春夏秋冬]', query))
    if len(seasons) != 1:
        return ''
    match = re.search(r'(' + STEM_ELEMENT + r')(?:日主|日元)?(?:[，,]?生(?:在|于|於)?|[在逢遇])?[三仲孟季初隆盛]?([春夏秋冬])', query)
    if match:
        return '三' + match[2] + match[1]
    match = re.search(r'([春夏秋冬])(?:天|季|月|日)?(?:里|生|论)?(?:的)?(' + STEM_ELEMENT + r')', query)
    if match:
        return '三' + match[1] + match[2]
    stems = set(re.findall(STEM_ELEMENT, query))
    if len(stems) == 1:
        return '三' + next(iter(seasons)) + next(iter(stems))
    return ''


# Standard solar-term month names for a literary/month-branch question. A civil month
# number alone cannot determine the branch across its solar-term boundary.
MONTH_ALIASES = dict(zip('寅卯辰巳午未申酉戌亥子丑', (
    ('正月','一月','孟春'), ('二月','仲春'), ('三月','季春'), ('四月','孟夏'),
    ('五月','仲夏'), ('六月','季夏'), ('七月','孟秋'), ('八月','仲秋'),
    ('九月','季秋'), ('十月','孟冬'), ('十一月','仲冬','冬月'), ('十二月','季冬','腊月'))))
MONTH_LABEL = re.compile(r'十一月|十二月|[正一二三四五六七八九十冬腊]月|[孟仲季][春夏秋冬]|[子丑寅卯辰巳午未申酉戌亥]月')


def month_cells(query, terms=()):
    names = MONTH_LABEL.findall(query)
    branches = {branch for branch, words in MONTH_ALIASES.items()
                if branch + '月' in names or ('公历' not in query and '阳历' not in query and set(words).intersection(names))}
    if not branches:
        return []
    # Read explicitly modified stems first, so mentions of the remedy do not displace the subject.
    label = '(?:' + '|'.join(re.escape(n) for n in names) + ')'
    stem = re.search(r'(' + STEM_ELEMENT + r'|[甲乙丙丁戊己庚辛壬癸]日)(?:日主|日元)?(?:生(?:在|于|於)?|在|逢)?' + label,query)
    if not stem:
        stem = re.search(label + r'(?:出生|生|的)?(' + STEM_ELEMENT + r'|[甲乙丙丁戊己庚辛壬癸]日)',query)
    stems = {m[0] for m in re.findall(STEM_ELEMENT + r'|[甲乙丙丁戊己庚辛壬癸]日',query)}
    if not stems and isinstance(terms, (list,tuple)):
        stems = {m[0] for t in terms[:8] if isinstance(t,str) for m in re.findall(STEM_ELEMENT + r'|[甲乙丙丁戊己庚辛壬癸]日', t)}
    if stem:
        day = stem[1][0]
    elif len(stems) == 1:
        day = next(iter(stems))
    else:
        return []
    return [day + '日' + b + '月' for b in MONTH_ALIASES if b in branches]


def search_terms(question, suggested):
    query = norm(question)[:1500]
    items = [t for t in sorted(SUBJECTS, key=lambda t: (-len(t), t)) if t in query and t not in BOOK_NAMES]
    items[:0] = month_cells(query, suggested)
    seasonal = seasonal_subject(query)
    if seasonal:
        items.insert(0, seasonal)
    items.extend(re.findall(r'[甲乙丙丁戊己庚辛壬癸]日[子丑寅卯辰巳午未申酉戌亥]月|[子丑寅卯辰巳午未申酉戌亥]月', query))
    # The semantic router may resolve a follow-up's implicit topic. Treat its terms literally.
    if isinstance(suggested, (tuple, list)):
        items += [norm(t.strip()) for t in suggested[:8] if isinstance(t, str) and 2 <= len(t.strip()) <= 14]
    for book in BOOK_NAMES:
        query = query.replace(book, ' ')
    for phrase in STOP.split(query):
        for word in re.findall(r'[\u3400-\u9fff]{2,18}', phrase):
            items.append(word)
    items.extend(alias for term, alternatives in RELATED.items() if term in query for alias in alternatives)
    return list(dict.fromkeys(t for t in items if t not in BOOK_NAMES and not STOP.fullmatch(t)))[:26]


def quote_window(quote, terms, limit=240):
    if len(quote) <= limit:
        return quote
    normalized = norm(quote)
    # Preserve the exact text. Prefer a passage centred on a longer matching expression.
    positions = [normalized.find(t) for t in sorted(terms, key=len, reverse=True) if t in normalized]
    center = positions[0] if positions else 0
    # Pick whole sentences/clauses when the working edition has punctuation.
    ends = [0] + [m.end() for m in re.finditer(r'[。；！？]', quote)] + [len(quote)]
    start = max(x for x in ends if x <= center)
    if center - start < limit:
        stop = max((x for x in ends if center < x <= start + limit), default=start)
        if stop > center:
            return quote[start:stop]
    # For an unpunctuated source the returned string remains a contiguous excerpt.
    offset = min(max(0, center - limit // 4), len(quote) - limit)
    return quote[offset:offset + limit]


def title_filter(question):
    query = norm(question)
    named = [name for name in BOOK_NAMES if name in query]
    required, standalone = {}, []
    for title in re.findall(r'《([^《》]+)》', query):
        book = next((name for name in BOOK_NAMES if name in title), None)
        parts = re.split(r'[·•:：]', title, maxsplit=1)
        if book and len(parts) == 2:
            required.setdefault(book, []).append(parts[1].strip())
        elif not book and (not named or title.startswith(('论','卷'))):
            standalone.append(title)

    def authorizes(book, chapter):
        book, chapter = norm(book), norm(chapter)
        if named and not any(name in book for name in named):
            return False
        chapters = standalone + [c for name, values in required.items() if name in book for c in values]
        return not chapters or any(chapter == c or chapter.endswith('·' + c) for c in chapters)
    return named, authorizes


def database_available():
    path = Path(os.getenv('GUIGUI_CLASSICS_DB', DEFAULT_DB))
    try:
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as con:
            con.execute('SELECT quote FROM passages LIMIT 0')
        return True
    except (OSError, sqlite3.Error):
        return False


EXACT_TRANS = str.maketrans({k:v for k,v in VARIANTS.items() if k not in '煞刦畧洩'})


def exact_norm(text):
    return unicodedata.normalize('NFKC', text).translate(EXACT_TRANS)


NON_TEXT = re.compile(r'[^\w]+|_', re.UNICODE)


def personal_source_filter(pillars, question):
    """Limit individual prescriptions to this natal cell or a named hypothetical comparison."""
    if pillars is None:
        return lambda row: True
    pillars = pillars if isinstance(pillars,dict) else {}
    day, month = pillars.get('day'), pillars.get('month')
    natal_stem = day[0] if isinstance(day,str) and len(day)==2 else ''
    natal_month = month[1] if isinstance(month,str) and len(month)==2 else ''
    cells = {(natal_stem,natal_month)} if natal_stem and natal_month else set()
    text = norm(question)
    if re.search(r'对比|比较|相比|对照|区别|异同|换成|换作|假如|假设|如果.{0,5}(?:是|换)',text):
        # Only words actually supplied by the user may broaden the scope. In a
        # comparison with no separately named month, hold the natal month fixed.
        for stem,branch in re.findall(r'([甲乙丙丁戊己庚辛壬癸])日([子丑寅卯辰巳午未申酉戌亥])月',text):
            cells.add((stem,branch))
        for mention in re.finditer(STEM_ELEMENT,text):
            word = mention[0]
            before, after = text[:mention.start()], text[mention.end():]
            # Comparing two remedies (e.g. 甲木 versus 乙木) does not make
            # either stem the subject of an alternative birth chart.
            if not (re.match(r'日(?:主|元|干)|[生在][于在]?'+'(?:'+MONTH_LABEL.pattern+')',after)
                    or re.search(r'(?:日主|日元|日干).{0,5}(?:是|为|换成|换作)$',before)
                    or re.search(r'三[春夏秋冬]$',before)):
                continue
            explicit = month_cells(text[mention.start():])
            if explicit:
                cells.update((c[0],c[2]) for c in explicit if c[0]==word[0])
            elif natal_month:
                cells.add((word[0],natal_month))
    stems = {s for s,_ in cells}
    def allowed(row):
        chapter = norm(row['chapter'])
        cell = re.search(r'([甲乙丙丁戊己庚辛壬癸])日([子丑寅卯辰巳午未申酉戌亥])月',row['heading'])
        if cell:
            return cell.groups() in cells
        if re.fullmatch(r'三[春夏秋冬]'+STEM_ELEMENT,chapter):
            # This text does not specify the GX month binding. Each seasonal
            # chapter can contain different prescriptions for its three months.
            return False
        marked = re.search(r'([甲乙丙丁戊己庚辛壬癸])日(?:[子丑寅卯辰巳午未申酉戌亥甲乙丙丁戊己庚辛壬癸]|生)',chapter)
        return not marked or marked[1] in stems
    return allowed


def exact_matches(candidate, question, limit=3, *, birth_pillars=None):
    """Check the *entire* proposed phrase in actual source text; never match the scope or headings."""
    if not isinstance(candidate, str) or len(candidate) > 600:
        return {}
    needle = NON_TEXT.sub('', exact_norm(candidate))
    if len(needle) < 3:
        return {}
    _, authorized_title = title_filter(question)
    eligible = personal_source_filter(birth_pillars,question)
    path = Path(os.getenv('GUIGUI_CLASSICS_DB', DEFAULT_DB))
    result, seen = {}, set()
    try:
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as con:
            con.row_factory = sqlite3.Row
            sql = "SELECT * FROM passages ORDER BY CASE WHEN id LIKE 'tx-%' THEN 1 ELSE 0 END, id"
            for row in con.execute(sql):
                if len(result) >= min(max(0,limit),8):
                    break
                chapter = row['book'], row['chapter']
                if chapter in seen or not authorized_title(*chapter) or not eligible(row):
                    continue
                raw = row['quote']
                compact = NON_TEXT.sub('', exact_norm(raw))
                start = compact.find(needle)
                if start == -1 or digest(raw) != row['sha']:
                    continue
                # Reconstruct the range in the source, keeping its original glyphs and punctuation.
                mapping = [i for i, char in enumerate(raw) for _ in NON_TEXT.sub('', exact_norm(char))]
                if len(mapping) != len(compact):
                    continue
                original = raw[mapping[start]:mapping[start + len(needle) - 1] + 1]
                if NON_TEXT.sub('', exact_norm(original)) != needle:
                    continue
                seen.add(chapter)
                result[row['id']] = {k: row[k] for k in ('book', 'chapter', 'scope', 'source_kind')} | {'quote': original}
    except (sqlite3.Error, OSError):
        logging.getLogger(__name__).warning('Private classic exact lookup unavailable')
    return result


def retrieve(question, *, terms=(), preferred_ids=(), limit=5, birth_pillars=None):
    path = Path(os.getenv('GUIGUI_CLASSICS_DB', DEFAULT_DB))
    if not path.is_file():
        return {}
    query = norm(question)
    named, authorized_title = title_filter(question)
    eligible = personal_source_filter(birth_pillars,question)
    subjects = search_terms(question, terms)
    seasonal = seasonal_subject(query)
    specific = month_cells(query, terms)
    if not subjects:
        return {}
    preferred = set(i for i in (preferred_ids or ()) if isinstance(i, str)) if isinstance(preferred_ids, (list, tuple)) else set()
    clauses = ' OR '.join('(instr(heading,?)>0 OR instr(lookup,?)>0)' for _ in subjects)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as con:
            con.row_factory = sqlite3.Row
            selected = con.execute('SELECT * FROM passages WHERE ' + clauses, [t for t in subjects for _ in range(2)])
            hits = []
            freq = Counter()
            for row in selected:
                book = norm(row['book'])
                if not authorized_title(book, row['chapter']) or not eligible(row):
                    continue
                # Several distinct month prescriptions can occupy the same chapter.
                # The hash-checked GX cell explicitly identifies the intended stem/month.
                if specific and book == '穷通宝鉴' and not any(c in row['heading'] for c in specific):
                    continue
                if seasonal and (book == '穷通宝鉴' or len(named) < 2):
                    if re.fullmatch(r'三[春夏秋冬]' + STEM_ELEMENT, row['chapter']) and row['chapter'] != seasonal:
                        continue
                    target = row['heading'] + row['lookup']
                    if seasonal[1] not in target or seasonal[2:] not in target:
                        continue
                matches = [(t, t in row['heading'], t in row['lookup']) for t in subjects if t in row['heading'] or t in row['lookup']]
                freq.update(t for t, _, _ in matches)
                hits.append((row, matches))
    except sqlite3.Error:
        logging.getLogger(__name__).warning('Private classic search database unavailable')
        return {}

    ranked = []
    for row, matches in hits:
        score = 0
        opening = norm(row['quote'][:40])
        for term, in_heading, in_text in matches:
            rarity = math.log1p(len(hits) / freq[term])
            weight = (1.0 if term in query else 0.65) * min(len(term), 6) ** 0.6
            score += rarity * weight * (1.0 + 1.6 * in_heading + 0.3 * in_text + 0.9 * (term in opening))
            if row['heading'].strip() in (term, '论' + term):
                score += 4 * weight
        if seasonal and row['chapter'] == seasonal:
            score += 12
            if row['id'].startswith('gx-') and '静态方法依据' in row['scope']:
                score += 12
        if specific and any(c in row['heading'] for c in specific):
            score += 15
            if '静态方法依据' in row['scope']:
                score += 8
        if row['id'] in preferred:
            score += 3
        ranked.append((score, row))
    if not ranked:
        return {}
    ranked.sort(key=lambda pair: (-pair[0], pair[1]['id']))
    # A comparison explicitly naming several books needs the best actual hit from
    # each before a book with denser wording can fill the shortlist.
    first_by_book = []
    if len(named) > 1:
        for name in named:
            candidate = next((p for p in ranked if name in norm(p[1]['book'])), None)
            if candidate:
                first_by_book.append(candidate)
    first_by_cell = []
    if len(specific) > 1:
        for cell in specific:
            candidate = next((p for p in ranked if cell in p[1]['heading']), None)
            if candidate:
                first_by_cell.append(candidate)
    results, quotes, chapters = {}, set(), Counter()
    candidates = first_by_book + first_by_cell + [p for p in ranked if p[0] >= ranked[0][0] * 0.33]
    for score, row in candidates:
        if len(results) >= min(max(0, limit), 8):
            break
        chapter = (row['book'], row['chapter'])
        if chapters[chapter] >= max(2,len(specific)) or digest(row['quote']) != row['sha']:
            continue
        quote = quote_window(row['quote'], subjects)
        if any(quote in q or q in quote for q in quotes):
            continue
        quotes.add(quote)
        chapters[chapter] += 1
        results[row['id']] = {k:row[k] for k in ('book','chapter','scope','source_kind')} | {'quote':quote}
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', required=True)
    parser.add_argument('--universal', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--corpus-root')
    args = parser.parse_args()
    print(json.dumps(build_database(args.seed, args.universal, args.output, args.corpus_root), ensure_ascii=False))
