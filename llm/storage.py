"""Read-only pieces of the conversation memory algorithm. The caller owns the SQLite connection."""
import heapq
import math
import re
import time
from datetime import datetime, timezone


class Fault(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(code)


def stamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')


def grams(s):
    chunks=re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+',s.lower())
    return {g for ch in chunks for g in ([ch] if ch.isascii() or len(ch)==1 else [ch[i:i+n] for n in (2,3) for i in range(len(ch)-n+1)])}


def memory(con, account, thread, question, current_id, *, recall=None, on_visible=None):
    # All prior messages are candidates across the owner's entire archive. Recent
    # turns remain in conversation order and lexical retrieval uses Chinese n-grams.
    turn_column = 'm.client_id,' if recall is not None else ''
    if recall and recall.edits:
        for uid, text in list(recall.edits.items()):
            state = memory_preferences(con, account, {'impression': {'id': uid, 'source': text}})
            recall.edits[uid] = state['impression']['source'] if state['impression'] else ''
    # An independently selected excerpt may refer to only the withdrawn
    # part of a still-visible message. Authorize it against the same view.
    if recall and recall.film_source and not con.execute(
            'SELECT 1 FROM memory_messages WHERE id=? AND instr(content,?)', recall.film_source).fetchone():
        recall.film_source = None
    owned = f"""SELECT m.rowid AS seq,m.id,m.conversation,{turn_column}m.role,
               coalesce(m.content || char(10) || d.detail, m.content) AS content,m.created_at,
               EXISTS(SELECT 1 FROM chat_images i WHERE i.user_message=m.id) AS photo
               FROM memory_messages m JOIN conversations c ON c.id=m.conversation
               LEFT JOIN feng_shui_details d ON d.answer=m.id WHERE c.account=? AND m.id<>?"""
    # Preserve every original turn across every private conversation when the
    # whole account fits. The budget includes per-row JSON and metadata overhead.
    from streaming import caption_text, plain_text, without_media
    def clean(row):
        # Strip media before any route or retrieval window can split a data URI.
        # This is only the model's text context. The conversation keeps its original.
        text = row['content']
        if row['photo']:
            return caption_text(text)
        text = without_media(text)
        return plain_text(text) if row['role'] == 'assistant' and isinstance(text, str) else text

    def visible(rows):
        selected = recall.select(rows, question, clean)
        if on_visible:
            on_visible(selected)
        return selected

    total = con.execute(f'SELECT COALESCE(SUM(length(content)+96),0) FROM ({owned})',
                        (account, current_id)).fetchone()[0]
    if total <= 48000:
        rows = con.execute(owned + ' ORDER BY m.rowid', (account, current_id))
        if recall is not None:
            rows = list(rows)
            if recall.meal_context(rows, clean):
                recall.scan_diet(rows, clean)
            rows = visible(rows)
        return {'archive': [{'role': r['role'], 'content': clean(r), 'at': r['created_at'],
                             'thread': r['conversation'], 'is_current': r['conversation']==thread}
                            for r in rows]}
    recent = list(reversed(con.execute(owned + ' AND m.conversation=? ORDER BY m.rowid DESC LIMIT 18',
                                      (account, current_id, thread)).fetchall()))
    skip = {row['id'] for row in recent}
    query = grams(question)
    best = []
    # Stream the entire archive. Only the best matching turns are kept in memory,
    # so account age does not increase per-request memory usage.
    if recall is not None and (diet := recall.meal_context(recent, clean)):
        # For meals, lexical neighbours cannot establish ownership or consent.
        # Scan only user turns in order and keep local continuity separately.
        if diet.allowed and not diet.done:
            recall.scan_diet(con.execute(owned + " AND m.role='user' ORDER BY m.rowid",
                                         (account, current_id)), clean)
        rows = ()
    else:
        rows = con.execute(owned, (account, current_id))
    for row in rows:
        if row['id'] in skip:
            continue
        overlap = query & grams(row['content'])
        if overlap:
            score = sum(len(w) for w in overlap) / math.sqrt(max(1, math.log(4 + len(row['content']))))
            entry = (score, row['seq'], row)
            if len(best) < 9:
                heapq.heappush(best, entry)
            elif entry[:2] > best[0][:2]:
                heapq.heapreplace(best, entry)
    selected = {}
    for _, seq, row in best:
        selected[seq] = row
        for condition in ('m.rowid<? ORDER BY m.rowid DESC', 'm.rowid>? ORDER BY m.rowid ASC'):
            neighbor = con.execute(owned + ' AND m.conversation=? AND ' + condition + ' LIMIT 1',
                                   (account, current_id, row['conversation'], seq)).fetchone()
            if neighbor and neighbor['id'] not in skip:
                selected[neighbor['seq']] = neighbor
    for row in con.execute(owned + ' AND m.conversation<>? ORDER BY m.rowid DESC LIMIT 6',
                           (account, current_id, thread)):
        selected[row['seq']] = row

    if recall and recall.film_source and recall.film_source[0] not in skip:
        # This exact owner statement can have zero lexical overlap with the request.
        row = con.execute(owned + ' AND m.id=?', (account, current_id, recall.film_source[0])).fetchone()
        if row:
            selected[row['seq']] = row

    def excerpt(row, limit):
        value = clean(row)
        if len(value) > limit:
            starts = list(range(0, len(value) - limit, max(1, limit // 2))) + [len(value) - limit]
            start = max(starts, key=lambda i: sum(len(g) for g in (query & grams(value[i:i + limit]))))
            value = ('…' if start else '') + value[start:start + limit] + ('…' if start + limit < len(value) else '')
        return {'role': row['role'], 'content': value, 'at': row['created_at'],
                'thread': row['conversation'], 'is_current': row['conversation']==thread}

    past = [selected[key] for key in sorted(selected)]
    if recall is not None:
        # Decide on whole turns before clipping; an adjacent assistant reply may
        # repeat a private fact even when its user turn did not match the query.
        keep = {r['id']: r for r in visible(sorted(past + recent, key=lambda r:r['seq']))}
        # Clip the projected text, never the original refusal under the same ID.
        past = [keep[r['id']] for r in past if r['id'] in keep]
        recent = [keep[r['id']] for r in recent if r['id'] in keep]
    return {'past_excerpts': [excerpt(row, 600) for row in past],
            'current_thread': [excerpt(row, 1500) for row in recent]}
