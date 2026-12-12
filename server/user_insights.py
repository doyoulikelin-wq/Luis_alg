"""Account directory, authorized archive inspection and account-level usage preferences and counters."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

import identity
import storage as db

ZONE = timezone(timedelta(hours=8))
EVENT_CODES = frozenset((
    'home.open', 'settings.open', 'history.open', 'birth.open', 'birth.edit', 'shape.open',
    'shape.natal', 'shape.dayun', 'shape.year', 'shape.month', 'shape.day', 'shape.hour',
    'shape.element', 'shape.core', 'shape.ask', 'chat.send', 'character.tap', 'character.expand', 'character.collapse',
))
UUID_PATTERN = r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS usage_v15_defaults (
        account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE)""",
    """CREATE TABLE IF NOT EXISTS usage_consent (
        account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS interaction_days (
        account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        local_day TEXT NOT NULL, code TEXT NOT NULL, count INTEGER NOT NULL CHECK(count>0),
        PRIMARY KEY(account,local_day,code)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS interaction_batches (
        id INTEGER PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        batch_id TEXT NOT NULL, checksum TEXT NOT NULL, version TEXT NOT NULL, build TEXT NOT NULL,
        received_day TEXT NOT NULL, UNIQUE(account,batch_id))""",
    "CREATE INDEX IF NOT EXISTS batches_by_user ON interaction_batches(account,id)",
    "CREATE INDEX IF NOT EXISTS batches_by_day ON interaction_batches(account,received_day)",
    "CREATE INDEX IF NOT EXISTS identity_audit_target ON identity_audit(target,id)",
    "CREATE INDEX IF NOT EXISTS directory_role_status ON identity_accounts(status)",
    "CREATE INDEX IF NOT EXISTS directory_threads ON conversations(account)",
    "CREATE INDEX IF NOT EXISTS directory_turn_roles ON messages(conversation,role)",
)


def initialize(con):
    for statement in SCHEMA:
        con.execute(statement)


def problem():
    raise db.Fault(422, 'invalid_usage', '请核对使用统计请求。')


def consent(con, account):
    row = con.execute('SELECT enabled FROM usage_consent WHERE account=?', (account,)).fetchone()
    if row is not None:
        return bool(row[0])
    return con.execute('SELECT 1 FROM usage_v15_defaults WHERE account=?',(account,)).fetchone() is not None


def enable_current_default(con, account):
    # This records which default applies, separately from a user's explicit setting.
    con.execute('INSERT OR IGNORE INTO usage_v15_defaults(account) VALUES(?)',(account,))


def set_consent(con, account, body):
    if set(body) != {'enabled'} or type(body['enabled']) is not bool:
        problem()
    enabled = body['enabled']
    con.execute('''INSERT INTO usage_consent(account,enabled,updated_at) VALUES(?,?,?)
                   ON CONFLICT(account) DO UPDATE SET enabled=excluded.enabled,updated_at=excluded.updated_at
                   WHERE usage_consent.enabled<>excluded.enabled''', (account, int(enabled), db.stamp()))
    if not enabled:
        con.execute('DELETE FROM interaction_days WHERE account=?', (account,))
        con.execute('DELETE FROM interaction_batches WHERE account=?', (account,))
    return {'enabled': enabled}


def day_now():
    return datetime.now(ZONE).date()


def record_events(con, account, body):
    if not consent(con, account):
        raise db.Fault(403, 'analytics_disabled', '使用统计未开启。')
    if set(body) != {'batch_id', 'version', 'build', 'events'}:
        problem()
    key, version, build, events = (body[k] for k in ('batch_id', 'version', 'build', 'events'))
    if (not isinstance(key, str) or not re.fullmatch(UUID_PATTERN, key) or
            not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){0,2}', version) or
            not isinstance(build, str) or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,5}){0,2}', build) or
            not isinstance(events, list) or not 1 <= len(events) <= len(EVENT_CODES)):
        problem()
    account_batch = (account, str(uuid.UUID(key)))
    counts = {}
    for event in events:
        if not isinstance(event, dict) or set(event) != {'code', 'count'}:
            problem()
        code, count = event['code'], event['count']
        if (not isinstance(code, str) or code not in EVENT_CODES or code in counts or
                type(count) is not int or not 1 <= count <= 1000):
            problem()
        counts[code] = count
    checksum = hashlib.sha256(json.dumps([version, build, counts], sort_keys=True).encode()).hexdigest()
    existing = con.execute('SELECT checksum FROM interaction_batches WHERE account=? AND batch_id=?',
                           account_batch).fetchone()
    if existing:
        if existing[0] != checksum:
            raise db.Fault(409, 'batch_conflict', '统计批次内容不一致。')
        return {'ok': True}
    local_day = day_now().isoformat()
    # Count only distinct batches, and only for the authenticated account. Retries were handled above.
    count_today = con.execute('SELECT count(*) FROM interaction_batches WHERE account=? AND received_day=?',
                              (account, local_day)).fetchone()[0]
    if count_today >= 2880:
        raise db.Fault(429, 'analytics_busy', '统计上报过于频繁，请稍后重试。')
    con.execute('''INSERT INTO interaction_batches(account,batch_id,checksum,version,build,received_day)
                   VALUES(?,?,?,?,?,?)''', (*account_batch, checksum, version, build, local_day))
    con.executemany('''INSERT INTO interaction_days VALUES(?,?,?,?) ON CONFLICT(account,local_day,code)
                       DO UPDATE SET count=count+excluded.count''',
                    ((account, local_day, code, count) for code, count in counts.items()))
    return {'ok': True}


def pagination(query, *, directory=False):
    allowed = {'limit', 'cursor'} | ({'q', 'status'} if directory else set())
    try:
        if len(query) > 1200:
            raise ValueError()
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=len(allowed))
        args = dict(pairs)
        if len(args) != len(pairs) or args.keys() - allowed:
            raise ValueError()
        if not re.fullmatch(r'[0-9]{1,2}', args.get('limit', '30')):
            raise ValueError()
        limit = int(args.get('limit', 30))
        if not 1 <= limit <= 50:
            raise ValueError()
        cursor = args.get('cursor') or None
        if cursor and (not re.fullmatch(r'[1-9][0-9]{0,18}', cursor) or int(cursor) >= 2**63):
            raise ValueError()
        text = args.get('q', '').strip()
        status = args.get('status', '')
        if len(text) > 100 or status not in ('', 'active', 'disabled', 'pending'):
            raise ValueError()
        return limit, int(cursor) if cursor else None, text, status
    except ValueError:
        raise db.Fault(400, 'invalid_filters', '请核对查找条件或分页参数。') from None


def page(rows, limit):
    selected = list(rows[:limit])
    last = str(selected[-1]['seq']) if len(rows) > limit else None
    return selected, last


# Private identity columns and security metadata are deliberately excluded from results.
SUMMARY = """SELECT a.rowid AS seq,a.id,a.username,i.phone,i.role,i.status,i.created_at,
    (SELECT at FROM chat_logins WHERE account=a.id ORDER BY id DESC LIMIT 1) AS last_login_at,
    (SELECT count(*) FROM conversations c JOIN messages m ON c.id=m.conversation
     WHERE c.account=a.id AND m.role='user') AS question_count,
    (SELECT coalesce(sum(count),0) FROM interaction_days WHERE account=a.id) AS interaction_count
    FROM accounts a JOIN identity_accounts i ON i.account=a.id"""


def public_row(row):
    return {k: row[k] for k in row.keys() if k != 'seq'}


def upper_prefix(value):
    # Half-open bounds keep prefix searches on the identity indices and treat '%' and '_' literally.
    chars = list(value)
    while chars and ord(chars[-1]) == 0x10ffff:
        chars.pop()
    if chars:
        return ''.join(chars[:-1]) + chr(ord(chars[-1]) + 1)
    return None


def list_users(con, query):
    limit, cursor, text, status = pagination(query, directory=True)
    filters, args = [], []
    if cursor is not None:
        filters.append('a.rowid < ?')
        args.append(cursor)
    if status:
        filters.append('i.status=?')
        args.append(status)
    if text:
        key = identity.name_key(text)
        upper = upper_prefix(key)
        # UNION lets SQLite use each identity index separately before loading the matching accounts.
        select = ['SELECT id FROM accounts WHERE id=?']
        search = [text]
        if upper:
            select.append('SELECT account FROM identity_accounts WHERE username_key>=? AND username_key<?')
            search.extend((key, upper))
        digits = re.sub(r'[ ()-]', '', key)
        if re.fullmatch(r'\+?[0-9]{1,16}', digits):
            for prefix in dict.fromkeys([digits, '+86' + digits] if not digits.startswith('+') else [digits]):
                select.append('SELECT account FROM identity_accounts WHERE phone>=? AND phone<?')
                search.extend((prefix, upper_prefix(prefix)))
        filters.append('a.id IN (' + ' UNION '.join(select) + ')')
        args.extend(search)
    where = (' WHERE ' + ' AND '.join(filters)) if filters else ''
    rows = con.execute(SUMMARY + where + ' ORDER BY a.rowid DESC LIMIT ?', (*args, limit + 1)).fetchall()
    selected, next_cursor = page(rows, limit)
    return {'items': [public_row(r) for r in selected], 'next_cursor': next_cursor}


def account_row(con, uid):
    row = con.execute(SUMMARY + ' WHERE a.id=?', (uid,)).fetchone()
    if row is None:
        raise db.Fault(404, 'user_missing', '账号不存在。')
    return row


def account_detail(con, uid):
    user = public_row(account_row(con, uid))
    identity = con.execute('''SELECT i.password_changed_at,i.privacy_version,i.consented_at,a.profile FROM accounts a
        JOIN identity_accounts i ON i.account=a.id WHERE a.id=?''', (uid,)).fetchone()
    needs_password = con.execute('SELECT 1 FROM identity_needs_password WHERE account=?',(uid,)).fetchone()
    state = {'disabled': 'disabled', 'pending': 'pending'}.get(user['status'], 'needs_reset' if needs_password else 'set')
    last = con.execute('SELECT version,build FROM interaction_batches WHERE account=? ORDER BY id DESC LIMIT 1',
                       (uid,)).fetchone()
    rows = con.execute('SELECT code,sum(count) AS count FROM interaction_days WHERE account=? '
                       'GROUP BY code ORDER BY count DESC,code', (uid,))
    events = [dict(r) for r in rows]
    since = (day_now() - timedelta(days=29)).isoformat()
    days = [dict(r) for r in con.execute('''SELECT local_day AS day,sum(count) AS count FROM interaction_days
        WHERE account=? AND local_day>=? GROUP BY local_day ORDER BY local_day DESC''', (uid, since))]
    active = con.execute('''SELECT count(*) FROM (
        SELECT date(at,'+8 hours') FROM chat_logins WHERE account=?
        UNION SELECT date(m.created_at,'+8 hours') FROM messages m JOIN conversations c ON c.id=m.conversation
              WHERE c.account=? AND m.role='user'
        UNION SELECT local_day FROM interaction_days WHERE account=?)''', (uid, uid, uid)).fetchone()[0]
    perf = con.execute("""SELECT count(CASE WHEN t.status NOT IN ('running','success','completed') THEN 1 END),
        round(avg(CASE WHEN t.status IN ('success','completed') THEN t.response_ms END)) FROM chat_attempts t
        JOIN messages m ON m.id=t.user_message JOIN conversations c ON c.id=m.conversation WHERE c.account=?""",
                       (uid,)).fetchone()
    return {'user': user, 'profile': json.loads(identity['profile']) if identity['profile'] else None,
            'password_state': state, 'password_changed_at': identity['password_changed_at'],
            'privacy_version': identity['privacy_version'], 'consented_at': identity['consented_at'],
            'analytics_enabled': consent(con, uid), 'active_days': active, 'events': events, 'days': days,
            'last_client_version': f"{last['version']} ({last['build']})" if last else None,
            'conversation_count': con.execute('SELECT count(*) FROM conversations WHERE account=?', (uid,)).fetchone()[0],
            'answer_count': con.execute("""SELECT count(*) FROM messages m JOIN conversations c ON c.id=m.conversation
                WHERE c.account=? AND m.role='assistant'""", (uid,)).fetchone()[0],
            'login_count': con.execute('SELECT count(*) FROM chat_logins WHERE account=?', (uid,)).fetchone()[0],
            'failed_attempt_count': perf[0], 'average_response_ms': int(perf[1]) if perf[1] is not None else None}


def list_history(con, uid, kind, thread, query):
    limit, cursor, _, _ = pagination(query)
    if not con.execute('SELECT 1 FROM accounts WHERE id=?', (uid,)).fetchone():
        raise db.Fault(404, 'user_missing', '账号不存在。')
    if kind == 'messages':
        db.own_thread(con, uid, thread)
        sql = """SELECT m.rowid AS seq,m.id,m.role,m.content,m.created_at,m.citations,s.shape_json FROM messages m
                 LEFT JOIN shape_turns s ON s.user_message=m.id WHERE m.conversation=? AND m.rowid>?
                 ORDER BY m.rowid LIMIT ?"""
        rows = con.execute(sql, (thread, cursor or 0, limit + 1)).fetchall()
        render = db.as_message
    elif kind == 'conversations':
        sql = """SELECT c.rowid AS seq,c.id,c.title,c.created_at,c.updated_at,
                 (SELECT count(*) FROM messages WHERE conversation=c.id) AS message_count
                 FROM conversations c WHERE c.account=? AND c.rowid<? ORDER BY c.rowid DESC LIMIT ?"""
        rows = con.execute(sql, (uid, cursor or 2**63-1, limit + 1)).fetchall()
        render = public_row
    else:
        sql = 'SELECT id AS seq,cast(id AS TEXT) AS id,at,ip FROM chat_logins WHERE account=? AND id<? ORDER BY id DESC LIMIT ?'
        rows = con.execute(sql, (uid, cursor or 2**63-1, limit + 1)).fetchall()
        render = public_row
    selected, next_cursor = page(rows, limit)
    return {'items': [render(row) for row in selected], 'next_cursor': next_cursor}


def route(con, token, verb, path, query, body, client_build=None):
    with con:
        # Keep authorization, the read and its audit together with role revocation/account deletion.
        con.execute('BEGIN IMMEDIATE')
        user = db.authenticate(con, token)
        uid = user['id']
        if path.startswith('/analytics/'):
            if path == '/analytics/consent' and verb == 'GET':
                if isinstance(client_build,str) and re.fullmatch(r'[0-9]{1,10}',client_build) and int(client_build)>=15:
                    enable_current_default(con,uid)
                return {'enabled': consent(con, uid)}
            if path == '/analytics/consent' and verb == 'PUT':
                return set_consent(con, uid, body)
            if path == '/analytics/events' and verb == 'POST':
                return record_events(con, uid, body)
            raise db.Fault(404, 'not_found', '未找到统计接口。')
        if user['role'] != 'admin' or user['status'] != 'active':
            raise db.Fault(403, 'admin_required', '需要管理员权限。')
        if verb != 'GET':
            raise db.Fault(405, 'read_only', '用户资料接口仅支持查看。')
        target = None
        if path == '/manage/users':
            action = 'users'
            result = list_users(con, query)
        else:
            match = re.fullmatch(r'/manage/users/(' + UUID_PATTERN + r')(?:/(logins|conversations)(?:/(' +
                                 UUID_PATTERN + r')/messages)?)?', path)
            if not match or (match[3] and match[2] != 'conversations'):
                raise db.Fault(404, 'not_found', '未找到管理接口。')
            target, kind, tid = match.groups()
            action = 'messages' if tid else (kind or 'detail')
            if not kind:
                if query:
                    raise db.Fault(400, 'invalid_filters', '详情无需分页参数。')
                result = account_detail(con, target)
            else:
                result = list_history(con, target, action, tid, query)
        identity.audit(con, uid, target, 'directory_' + action)
        return result
