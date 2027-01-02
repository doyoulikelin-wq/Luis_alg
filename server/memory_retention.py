"""Freeze the effects of a disappearing instruction, never the instruction itself."""
from collections import defaultdict
import json
import re

import advisory_routing
import dietary_preferences as diet
import memory_events as events


class _Sources(diet.DietaryMemory):
    """Trace accepted facts, including older copies that replay could uncover."""
    def __init__(self):
        super().__init__('', True)
        self.filling = True
        self.sources = defaultdict(dict)
        self.removed = defaultdict(dict)

    def _invalidate(self, key):
        for uid, clause in self.sources.pop(key, {}).items():
            self.removed[uid][key] = clause

    def _disable(self, targets):
        if self.deleting:
            for key in targets:
                self._invalidate(key)
        super()._disable(targets)

    def _drop(self, targets):
        if self.deleting:
            for key in targets:
                self._invalidate(key)
        super()._drop(targets)

    def record(self, key, clause, lifted):
        if self.deleting:
            if lifted or self._facts.get(key) != clause:
                self._invalidate(key)
        elif not lifted:
            self.sources[key][self.uid] = clause
        super().record(key, clause, lifted)


def _fact_changes(con, account, thread, until, cutoffs):
    trace = _Sources()
    speakers = defaultdict(advisory_routing.SpeakerState)
    # A category withdrawal can name the field without repeating any genre.
    film_until = max((seq for term, (seq, _) in cutoffs.items()
                      if events._FILM_MENTION.fullmatch(term) and not re.fullmatch(events._GENRE, term)), default=0)
    rows = con.execute("""SELECT m.rowid,m.id,m.conversation,m.content,n.text,n.edited_at,n.confirmed,
            n.user_message IS NOT NULL AS noted
        FROM memory_messages m JOIN conversations c ON c.id=m.conversation
        LEFT JOIN impression_notes n ON n.user_message=m.id AND NOT EXISTS (
          SELECT 1 FROM memory_invalidations i WHERE i.source=m.id AND i.mask_note)
        WHERE c.account=? AND m.rowid<=? AND m.role='user'
          AND NOT EXISTS(SELECT 1 FROM chat_images WHERE user_message=m.id)
        ORDER BY m.rowid""", (account, max(until, film_until)))
    for seq, uid, origin, text, note, edited, confirmed, noted in rows:
        if noted and (not note or edited or confirmed and not events.insight.is_generated(note)):
            text = note if confirmed and note else ''
        if speakers[origin].observe(text):
            trace.uid, trace.deleting = uid, origin == thread
            if (seq <= film_until and not trace.deleting and not events._other(text)
                    and not events.questions._QUOTE.search(text) and not events.light_dialogue.writing_task(text)
                    and not events.feng_shui.TRANSLATION.search(text)):
                for match in events._FILM_PREFERENCE.finditer(text):
                    trace.removed[uid][match[0]] = match[0]
            trace.observe(origin, text)
    siblings = defaultdict(list)
    for sources in trace.sources.values():
        for uid, clause in sources.items():
            if uid in trace.removed:
                siblings[uid].append(clause)
    return trace.removed, siblings


def _remaining(text, removed, siblings):
    """Keep siblings in a compound ingredient list, and unrelated clauses."""
    kept, found = [], set()
    for part in re.split(r'(?<=[，,。！？!?；;\n])', text):
        if not part:
            continue
        body = part.rstrip('，,。！？!?；;\n')
        if diet._OTHER.search(body):
            kept.append(part)
            continue
        offset = diet._FACT_PREFIX.match(body).end()
        fact = diet._FACT.fullmatch(body[offset:])
        if fact and (item := fact['item']) and diet._ITEM_LIST.search(item):
            pieces = re.split('(' + diet._ITEM_LIST.pattern + ')', item)
            rest = ''
            for i in range(0, len(pieces), 2):
                key = pieces[i].removesuffix('馅儿').removesuffix('馅')
                if key in removed:
                    found.add(key)
                else:
                    rest += (pieces[i-1] if rest else '') + pieces[i]
            if rest:
                kept.append(part[:offset+fact.start('item')] + rest + part[offset+fact.end('item'):])
            continue
        matched = {key for key, clause in removed.items()
                   if clause in body or clause.removeprefix('我') in body}
        if matched:
            found.update(matched)
        else:
            # A surviving dependent clause may have borrowed its subject
            # from the removed one. Reuse only a clause the parser accepted.
            if not kept:
                for clause in siblings:
                    if clause not in body and body.endswith(clause.removeprefix('我')):
                        part = clause + part[len(body):]
                        break
            kept.append(part)
    # A normalized correction can have no literal source span. Never re-expose
    # the original on a failed alignment.
    if removed.keys() - found:
        return ''
    return ''.join(kept).strip('，,')


def _ranges(original, visible):
    """SQLite substr uses one-based Unicode offsets. Rebase on every deletion."""
    if not visible:
        return []
    if (start := original.find(visible)) >= 0:
        return [[start + 1, len(visible)]]
    spans = []
    offset = 0
    for char in visible:
        pos = original.find(char, offset)
        if pos < 0:
            return []
        if not spans or pos != offset:
            spans.append([pos + 1, 1])
        else:
            spans[-1][1] += 1
        offset = pos + 1
    return spans


def _mask(con, uid, visible):
    original, thread, client, role = con.execute(
        'SELECT content,conversation,client_id,role FROM messages WHERE id=?', (uid,)).fetchone()
    spans = _ranges(original, visible)
    con.execute('INSERT OR REPLACE INTO memory_invalidations(source,kept) VALUES(?,?)', (uid, json.dumps(spans)))
    if role == 'user':
        # A reply can echo a value without repeating its field name.
        con.execute("""INSERT OR REPLACE INTO memory_invalidations(source,kept)
                       SELECT id,'[]' FROM messages WHERE conversation=? AND client_id=? AND role='assistant'""",
                    (thread, client))


def preserve_withdrawals(con, account, thread):
    commands = set()
    until = 0
    for seq, text in con.execute("""SELECT rowid,content FROM memory_messages
            WHERE conversation=? AND role='user'""", (thread,)):
        if events._ERASE.search(text):
            commands.add(seq)
        if diet._CANDIDATE.search(text):
            until = max(until, seq)
    if not (commands or until):
        return
    cutoffs = {}
    if commands:
        redactions, all_cutoffs = events._withdrawals(con, account)
        cutoffs = {field: cutoff for field, cutoff in all_cutoffs.items() if cutoff[0] in commands}
    removed, siblings = _fact_changes(con, account, thread, until, cutoffs)
    if not (cutoffs or removed):
        return
    until = max(until, max(commands, default=0))
    if cutoffs:
        for qid, text, answer, at in con.execute("""SELECT question_id,text,answer,answered_at
                FROM impression_questions WHERE account=? AND state='answered'""", (account,)):
            if any((at or '') <= end and events._names(term, text + answer)
                   for term, (_, end) in cutoffs.items()):
                con.execute('INSERT OR IGNORE INTO memory_answer_invalidations VALUES(?,?)', (account, qid))
    changes = {}
    for uid, facts in removed.items():
        text = con.execute('SELECT content FROM memory_messages WHERE id=?', (uid,)).fetchone()[0]
        changes[uid] = _remaining(text, facts, siblings[uid])
    if cutoffs:
        # Preserve the live projection's handling of quoted fields, third
        # parties and unlabelled assistant echoes, independent of search rank.
        rows = con.execute("""SELECT m.rowid AS seq,m.id,m.conversation,m.client_id,m.role,m.content,m.created_at
            FROM memory_messages m JOIN conversations c ON c.id=m.conversation
            WHERE c.account=? AND m.conversation<>? AND m.rowid<=? ORDER BY m.rowid""",
            (account, thread, until)).fetchall()
        visible = events._project_withdrawals(rows, changes, cutoffs, lambda r: r['content'])
        remaining = {r['id']: r['content'] for r in visible}
        changes = {r['id']: remaining.get(r['id'], '') for r in rows
                   # Keep earlier control events effective. They are already
                   # removed from the context by the live projection.
                   if remaining.get(r['id']) != r['content']
                   and not (redactions.get(r['id']) == '' and events._ERASE.search(r['content']))}
    for uid, visible in changes.items():
        _mask(con, uid, visible)
