"""Private account, session, archive and retrieval storage."""
import base64
import contextlib
import hashlib
import heapq
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

TTL = 90 * 24 * 3600
REPORT_TTL = 3600
SESSION_LIFETIMES = {'app': TTL, 'report': REPORT_TTL, 'lab': 8 * 3600}
DB = Path(os.environ.get('GUIGUI_DB', '/var/lib/example-app/archive.sqlite3'))
SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts (
 id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_digest TEXT NOT NULL, profile TEXT,
 guide_completed INTEGER NOT NULL DEFAULT 0 CHECK(guide_completed IN (0,1)));
CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_account ON sessions(account);
CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS threads_account ON conversations(account,updated_at);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, client_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, citations TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(conversation,client_id,role));
CREATE INDEX IF NOT EXISTS archive_conversation ON messages(conversation);
-- Only ranges into a surviving message, never a copy of a withdrawn value.
-- An empty array hides the entire message, including any joined answer details.
CREATE TABLE IF NOT EXISTS memory_invalidations (
 source TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 kept TEXT NOT NULL, mask_note INTEGER NOT NULL DEFAULT 1);
CREATE VIEW IF NOT EXISTS memory_messages AS
 SELECT m.rowid AS rowid,m.id,m.conversation,m.client_id,m.role,
        CASE WHEN i.source IS NULL THEN m.content ELSE (
          SELECT group_concat(fragment,'') FROM (
            SELECT substr(m.content,json_extract(value,'$[0]'),json_extract(value,'$[1]')) AS fragment
            FROM json_each(i.kept) ORDER BY key
          )
        ) END AS content,m.citations,m.created_at
 FROM messages m LEFT JOIN memory_invalidations i ON i.source=m.id
 WHERE i.source IS NULL OR i.kept <> '[]';
CREATE TABLE IF NOT EXISTS answer_modes (
 answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 answer_mode TEXT NOT NULL CHECK(answer_mode IN ('renli','tianji')));
CREATE TABLE IF NOT EXISTS answer_views (
 answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 view_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS impression_days (
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 day TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(account,day));
CREATE TABLE IF NOT EXISTS impression_questions (
 account TEXT NOT NULL, day TEXT NOT NULL, slot INTEGER NOT NULL CHECK(slot IN (1,2)),
 question_id TEXT NOT NULL, text TEXT NOT NULL, choices TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','answered','skipped','forgotten','retired')),
 answer TEXT, answered_at TEXT, PRIMARY KEY(account,question_id), UNIQUE(account,day,slot),
 FOREIGN KEY(account,day) REFERENCES impression_days(account,day) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS impression_notes (
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 user_message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 text TEXT, source TEXT, confirmed INTEGER NOT NULL DEFAULT 0, welcomed INTEGER NOT NULL DEFAULT 0,
 edited_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS impression_current ON impression_notes(account) WHERE text IS NOT NULL;
-- A new edit or answer is an independent statement, even in the same second.
CREATE TRIGGER IF NOT EXISTS memory_note_edit AFTER UPDATE OF text ON impression_notes
 BEGIN UPDATE memory_invalidations SET mask_note=0 WHERE source=NEW.user_message; END;
CREATE TABLE IF NOT EXISTS memory_answer_invalidations (
 account TEXT NOT NULL, question_id TEXT NOT NULL, PRIMARY KEY(account,question_id),
 FOREIGN KEY(account,question_id) REFERENCES impression_questions(account,question_id) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS memory_answer_edit AFTER UPDATE OF answer ON impression_questions
 BEGIN DELETE FROM memory_answer_invalidations WHERE account=NEW.account AND question_id=NEW.question_id; END;
CREATE TABLE IF NOT EXISTS memory_mentions (
 source TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS chat_images (
 user_message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 digest TEXT NOT NULL, jpeg BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS chat_image_extras (
 id TEXT PRIMARY KEY, user_message TEXT NOT NULL REFERENCES chat_images(user_message) ON DELETE CASCADE,
 position INTEGER NOT NULL CHECK(position BETWEEN 2 AND 4), digest TEXT NOT NULL, jpeg BLOB NOT NULL,
 UNIQUE(user_message,position));
CREATE TABLE IF NOT EXISTS shape_turns (
 user_message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 shape_json TEXT, mechanism_topic TEXT);
CREATE TABLE IF NOT EXISTS ripple_readings (
 answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 revision TEXT NOT NULL, observed_at TEXT NOT NULL, timezone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feng_shui_details (
 answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 detail TEXT NOT NULL,
 kind TEXT NOT NULL DEFAULT 'feng_shui' CHECK(kind IN ('feng_shui','professional')));
CREATE TABLE IF NOT EXISTS shape_daily_usage (
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 local_day TEXT NOT NULL, answered INTEGER NOT NULL CHECK(answered BETWEEN 1 AND 2),
 PRIMARY KEY(account,local_day));

CREATE TABLE IF NOT EXISTS archive_versions(account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS chat_logins (
 id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 session_digest TEXT NOT NULL UNIQUE, at TEXT NOT NULL, ip TEXT);
CREATE INDEX IF NOT EXISTS chat_logins_account ON chat_logins(account,id);
CREATE TABLE IF NOT EXISTS chat_attempts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_message TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
 login_id INTEGER REFERENCES chat_logins(id) ON DELETE SET NULL, request_ip TEXT,
 started_at TEXT NOT NULL, finished_at TEXT, response_ms INTEGER, status TEXT NOT NULL, error_code TEXT,
 chart_json TEXT NOT NULL, usage_json TEXT);
CREATE INDEX IF NOT EXISTS chat_attempts_message ON chat_attempts(user_message,id);
CREATE TABLE IF NOT EXISTS personal_readings (
 answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 attempt INTEGER NOT NULL UNIQUE REFERENCES chat_attempts(id) ON DELETE CASCADE,
 revision TEXT NOT NULL, timezone TEXT NOT NULL, scope_json TEXT NOT NULL);
'''

class Fault(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(code)


def conn():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    return con


def initialize():
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.closing(conn()) as con, con:
        con.execute('PRAGMA journal_mode=WAL')
        con.executescript(SCHEMA)
        # All rows written before the introduction of kind were feng shui readings.
        con.execute('BEGIN IMMEDIATE')
        if 'kind' not in {r['name'] for r in con.execute('PRAGMA table_info(feng_shui_details)')}:
            con.execute("ALTER TABLE feng_shui_details ADD COLUMN kind TEXT NOT NULL DEFAULT 'feng_shui' "
                        "CHECK(kind IN ('feng_shui','professional'))")
        if 'edited_at' not in {r['name'] for r in con.execute('PRAGMA table_info(impression_notes)')}:
            con.execute('ALTER TABLE impression_notes ADD COLUMN edited_at TEXT')
        con.commit()
        import identity
        import lab_store
        import materials
        import user_insights
        import image_chart
        identity.initialize(con)
        user_insights.initialize(con)
        lab_store.initialize(con)
        materials.initialize(con)
        image_chart.initialize(con)
    DB.chmod(0o600)


def stamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')


def digest(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=96*1024*1024)
    return base64.b64encode(salt + key).decode()


def matches(password, stored):
    return hmac.compare_digest(digest(password, base64.b64decode(stored)[:16]), stored)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session_digest(token, *, scope='app'):
    # Existing App keys are bare hashes. Each browser application has a distinct namespace.
    if scope not in SESSION_LIFETIMES:
        raise ValueError('unknown session scope')
    return ('' if scope == 'app' else scope + ':') + token_hash(token)


def authenticate(con, token, *, scope='app'):
    row = con.execute("SELECT a.*,i.phone,i.role,i.status,s.expires FROM sessions s JOIN accounts a ON a.id=s.account "
                      "JOIN identity_accounts i ON i.account=a.id WHERE s.digest=? AND s.expires>? AND i.status='active'",
                      (session_digest(token, scope=scope),int(time.time()))).fetchone()
    if not row:
        raise Fault(401,'session_expired','请重新登录。')
    return row


def authenticate_app(con, token):
    """Renew once at the App request boundary, before handler transactions."""
    user = authenticate(con, token)
    if user['expires'] >= int(time.time()) + TTL:
        return user
    with con:
        # Recheck time after acquiring the lock. A concurrent logout or expiry wins.
        con.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        con.execute('UPDATE sessions SET expires=? WHERE digest=? AND expires>? AND expires<?',
                    (now + TTL, session_digest(token), now, now + TTL))
        return authenticate(con, token)


def own_thread(con, account, thread):
    row=con.execute('SELECT id,title,created_at,updated_at FROM conversations WHERE account=? AND id=?',(account,thread)).fetchone()
    if not row:
        raise Fault(404,'not_found','会话不存在。')
    return dict(row)


def archive_version(con, account):
    row=con.execute('SELECT revision FROM archive_versions WHERE account=?',(account,)).fetchone()
    return row[0] if row else 0


def delete_conversation(con, account, thread):
    """Run inside the authenticated delete transaction, before the FK cascade."""
    from memory_retention import preserve_withdrawals
    own_thread(con, account, thread)
    preserve_withdrawals(con, account, thread)
    con.execute('DELETE FROM conversations WHERE id=? AND account=?', (thread, account))
    con.execute('INSERT INTO archive_versions VALUES(?,1) ON CONFLICT(account) '
                'DO UPDATE SET revision=revision+1', (account,))


def memory_preferences(con, account, state):
    """Project confirmed settings for recall, leaving the settings screen intact."""
    if state.get('answers'):
        hidden = {r[0] for r in con.execute(
            'SELECT question_id FROM memory_answer_invalidations WHERE account=?', (account,))}
        if hidden:
            state = dict(state, answers=[a for a in state['answers'] if a['id'] not in hidden])
    if note := state.get('impression'):
        row = con.execute("""SELECT m.content,(SELECT content FROM memory_messages WHERE id=m.id)
            FROM memory_invalidations i
            JOIN messages m ON m.id=i.source JOIN conversations c ON c.id=m.conversation
            WHERE i.source=? AND i.mask_note AND c.account=?""", (note.get('id'), account)).fetchone()
        if row:
            original, visible = row
            projected = (dict(note, source=visible, text=visible)
                         if visible and note['source'] in (original, visible) else None)
            state = dict(state, impression=projected)
    return state


# Each message remains one row, including in paginated administrator reports.
IMAGE_COLUMNS = """i.user_message AS image_id,
    (SELECT group_concat(id) FROM (
        SELECT id FROM chat_image_extras WHERE user_message=i.user_message ORDER BY position
    )) AS extra_ids"""


def image_fields(row):
    if 'image_id' not in row.keys() or not row['image_id']:
        return {}
    ids = [row['image_id']]
    if row['extra_ids']:
        ids.extend(row['extra_ids'].split(','))
    return {'image_id': ids[0], 'image_ids': ids}


def image_digests(con, uid):
    rows = con.execute("""
        SELECT digest,1 AS position FROM chat_images WHERE user_message=?
        UNION ALL
        SELECT digest,position FROM chat_image_extras WHERE user_message=? ORDER BY position
        """, (uid, uid))
    return [r['digest'] for r in rows]


def save_images(con, uid, digests, images):
    con.execute('INSERT INTO chat_images(user_message,digest,jpeg) VALUES(?,?,?)',
                (uid, digests[0], images[0]))
    for index in range(1, len(images)):
        con.execute('INSERT INTO chat_image_extras(id,user_message,position,digest,jpeg) VALUES(?,?,?,?,?)',
                    (str(uuid.uuid4()), uid, index + 1, digests[index], images[index]))


def as_message(row):
    from streaming import plain_text
    assistant = row['role'] == 'assistant'
    content = plain_text(row['content']) if assistant and isinstance(row['content'], str) else row['content']
    result = {'id': row['id'], 'role': row['role'], 'content': content,
              'created_at': row['created_at'], 'citations': json.loads(row['citations'])}
    result.update(image_fields(row))
    if 'shape_json' in row.keys() and row['shape_json']:
        result['shape_context'] = json.loads(row['shape_json'])
    if 'reference_json' in row.keys() and row['reference_json']:
        result['image_reference'] = json.loads(row['reference_json'])
    if 'detail' in row.keys() and row['detail']:
        result['detail'] = plain_text(row['detail']) if assistant and isinstance(row['detail'], str) else row['detail']
    # A history refresh can recover a committed turn without resubmitting a cancelled request.
    if row['role'] == 'assistant' and 'client_id' in row.keys():
        result['client_id'] = row['client_id']
    if 'answer_mode' in row.keys() and row['answer_mode']:
        result['answer_mode'] = row['answer_mode']
    if 'view_json' in row.keys() and row['view_json']:
        result['tianji_view'] = json.loads(row['view_json'])
    return result


def turn_messages(con, thread, client=None, *, after=0, limit=None):
    query = (f'SELECT m.rowid AS seq, m.*, s.shape_json, r.reference_json, {IMAGE_COLUMNS}, d.detail, a.answer_mode, v.view_json FROM messages m '
             'LEFT JOIN answer_modes a ON a.answer=m.id '
             'LEFT JOIN answer_views v ON v.answer=m.id '
             'LEFT JOIN shape_turns s ON s.user_message=m.id '
             'LEFT JOIN image_references r ON r.user_message=m.id '
             'LEFT JOIN chat_images i ON i.user_message=m.id '
             'LEFT JOIN feng_shui_details d ON d.answer=m.id '
             'WHERE m.conversation=?')
    args = (thread,)
    if client is not None:
        query += ' AND m.client_id=?'
        args += (client,)
    if limit is not None:
        return con.execute(query + ' AND m.rowid>? ORDER BY m.rowid LIMIT ?', (*args, after, limit)).fetchall()
    return con.execute(query+' ORDER BY m.rowid', args).fetchall()


_RECENT_TURNS = 6


def recent_answers(con, thread):
    """The same six completed exchanges used for resolving ellipses, newest first."""
    return con.execute("""SELECT a.answer_mode, u.content AS question, u.id AS user_id, m.id AS answer_id,
        i.user_message IS NOT NULL AS photo, s.shape_json <> 'null' AS shape
        FROM messages m LEFT JOIN answer_modes a ON a.answer=m.id
        JOIN memory_messages u ON u.conversation=m.conversation AND u.client_id=m.client_id AND u.role='user'
        LEFT JOIN chat_images i ON i.user_message=u.id
        LEFT JOIN shape_turns s ON s.user_message=u.id
        WHERE m.conversation=? AND m.role='assistant' ORDER BY m.rowid DESC LIMIT ?""",
        (thread, _RECENT_TURNS)).fetchall()


def speaker_history(con, thread, recent):
    """Replay completed requests in order only for a thread with a device handover."""
    if len(recent) < _RECENT_TURNS:
        for row in reversed(recent):
            if row['question']:
                yield row['question']
        return
    # Replay the original speaker sequence, not a second vocabulary of
    # device names. This iterator is only used to establish ownership.
    for (text,) in con.execute("""SELECT u.content FROM messages u
            JOIN messages a ON a.conversation=u.conversation AND a.client_id=u.client_id AND a.role='assistant'
            WHERE u.conversation=? AND u.role='user' ORDER BY u.rowid""", (thread,)):
        yield text


def translation_requests(con, thread, recent):
    """Only completed requests in this conversation can establish a standing instruction."""
    for row in recent:
        if row['answer_mode'] == 'tianji':
            return
        yield row['question']
    if len(recent) == _RECENT_TURNS:
        for mode, question in con.execute("""SELECT a.answer_mode, u.content FROM messages m
                JOIN messages u ON u.conversation=m.conversation AND u.client_id=m.client_id AND u.role='user'
                LEFT JOIN answer_modes a ON a.answer=m.id
                WHERE m.conversation=? AND m.role='assistant' ORDER BY m.rowid DESC LIMIT -1 OFFSET ?""",
                (thread, _RECENT_TURNS)):
            if mode == 'tianji':
                break
            yield question


def save_detail(con, aid, detail, *, kind='feng_shui'):
    if detail:
        con.execute('INSERT INTO feng_shui_details(answer,detail,kind) VALUES(?,?,?)', (aid, detail, kind))


def save_view(con, aid, view):
    if view is not None:
        con.execute('INSERT INTO answer_views(answer,view_json) VALUES(?,?)',
                    (aid, json.dumps(view, ensure_ascii=False, separators=(',', ':'), allow_nan=False)))


def last_feng_shui(con, thread):
    """Only the latest reply can carry a feng shui topic into the next turn."""
    row = con.execute("""SELECT u.content AS question, d.detail FROM messages a
        JOIN messages u ON u.conversation=a.conversation AND u.client_id=a.client_id AND u.role='user'
        LEFT JOIN feng_shui_details d ON d.answer=a.id AND d.kind='feng_shui'
        WHERE a.conversation=? AND a.role='assistant' ORDER BY a.rowid DESC LIMIT 1""", (thread,)).fetchone()
    return dict(row) if row and row['detail'] else None


def prior_shape(con, thread, revision):
    # An explicit clear is a barrier, even if sending that turn subsequently failed.
    row=con.execute("SELECT s.shape_json FROM messages u JOIN shape_turns s ON s.user_message=u.id "
                    "WHERE u.conversation=? AND u.role='user' AND s.shape_json IS NOT NULL AND "
                    "(s.shape_json='null' OR EXISTS (SELECT 1 FROM messages a WHERE a.conversation=u.conversation "
                    "AND a.client_id=u.client_id AND a.role='assistant')) ORDER BY u.rowid DESC LIMIT 1",
                    (thread,)).fetchone()
    if row is None: return None
    shape=json.loads(row[0])
    return shape if shape and shape['profile_revision']==revision else None


def last_mechanism(con, thread):
    row=con.execute("SELECT s.mechanism_topic FROM messages a JOIN messages u ON u.conversation=a.conversation "
                    "AND u.client_id=a.client_id AND u.role='user' LEFT JOIN shape_turns s ON s.user_message=u.id "
                    "WHERE a.conversation=? AND a.role='assistant' ORDER BY a.rowid DESC LIMIT 1",(thread,)).fetchone()
    return row[0] if row else None


def count_shape_answer(con, account):
    """Called inside the same write transaction as the completed assistant message."""
    day=datetime.fromtimestamp(time.time(), timezone(timedelta(hours=8))).date().isoformat()
    return con.execute('INSERT INTO shape_daily_usage VALUES(?,?,1) ON CONFLICT(account,local_day) '
                       'DO UPDATE SET answered=answered+1 WHERE answered<2',(account,day)).rowcount == 1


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

if __name__=='__main__':
    import sys
    if sys.argv[1:] == ['initialize']:
        initialize()
    else:
        raise SystemExit('Use initialize. Users register with their phone in the app.')
