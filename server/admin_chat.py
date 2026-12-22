"""Read-only administrator queries and per-turn observation records."""
from datetime import date, datetime, time, timedelta, timezone
import ipaddress
import json
import re
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

import storage as db

PILLAR = re.compile('[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]')
NATAL = ('year', 'month', 'day', 'hour')
ZONE = ZoneInfo('Asia/Shanghai')


def source_ip(peer, headers):
    try:
        address = ipaddress.ip_address(peer)
        if address.is_loopback and headers.get('X-Real-IP') is not None:
            address = ipaddress.ip_address(headers['X-Real-IP'])
        return str(address)
    except ValueError:
        return None


def pillars(data, names):
    if not isinstance(data, dict):
        return None
    out = {}
    for key in names:
        value = data.get(key)
        if isinstance(value, str) and PILLAR.fullmatch(value):
            out[key] = value
        elif key == 'luck' and key in data and value is None:
            out[key] = None
    return out or None


def chart_snapshot(profile, body):
    """Save the validated profile pillars and supplied observation separately, at send time."""
    native = body.get('analysis_input')
    native = native if isinstance(native, dict) else {}
    samples = native.get('samples')
    sample = samples[0] if isinstance(samples, list) and len(samples) == 1 and isinstance(samples[0], dict) else {}
    at = sample.get('at')
    if not isinstance(at, str) or len(at) > 48:
        at = None
    else:
        try:
            if datetime.fromisoformat(at.replace('Z', '+00:00')).utcoffset() is None:
                at = None
        except ValueError:
            at = None
    profile = profile or {}
    return {'natal': pillars(profile.get('pillars'), NATAL), 'hour_known': profile.get('hour_known'),
            'submitted_natal': pillars(native.get('pillars'), NATAL),
            'flow': pillars(sample.get('pillars'), ('luck', *NATAL)), 'observation_at': at}


def begin_attempt(con, message_id, token, ip, started_at, chart):
    return con.execute("""INSERT INTO chat_attempts
        (user_message,login_id,request_ip,started_at,status,chart_json)
        VALUES (?,(SELECT id FROM chat_logins WHERE session_digest=?),?,?,'running',?)""",
        (message_id, db.token_hash(token), ip, started_at, json.dumps(chart, ensure_ascii=False))).lastrowid


def finish_attempt(con, identity, status, elapsed, usage, error=None):
    con.execute("""UPDATE chat_attempts SET status=?,finished_at=?,response_ms=?,usage_json=?,error_code=?
                   WHERE id=? AND status='running'""",
                (status, db.stamp(), max(0, round(elapsed * 1000)), json.dumps(usage), error, identity))


def recover_attempts(con):
    # Only the newly bound service process calls this, before accepting traffic.
    con.execute("UPDATE chat_attempts SET status='interrupted' WHERE status='running'")


def parse_filters(raw, kind):
    allowed = {'account', 'from', 'to', 'limit', 'cursor'}
    if kind in ('turns', 'report'):
        allowed.add('conversation_id')
    if kind == 'report':
        allowed.update(('q', 'images'))
    try:
        if len(raw) > 2000:
            raise ValueError()
        pairs = parse_qsl(raw, keep_blank_values=True, max_num_fields=len(allowed))
        query = dict(pairs)
        if len(pairs) != len(query) or query.keys() - allowed:
            raise ValueError()
        query = {k: v for k, v in query.items() if v}
        if any(len(query.get(key, '')) > 80 for key in ('account', 'conversation_id', 'q')):
            raise ValueError()
        if query.get('images', '1') != '1':
            raise ValueError()
        for key, bound in [('limit', 50), ('cursor', 2**63-1)]:
            if key in query and (not re.fullmatch(r'[0-9]{1,19}', query[key]) or not 1 <= int(query[key]) <= bound):
                raise ValueError()
        bounds = {}
        for key in ('from', 'to'):
            if key not in query:
                continue
            value = query[key]
            if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
                day = date.fromisoformat(value) + timedelta(days=int(key == 'to'))
                when = datetime.combine(day, time.min, tzinfo=ZONE)
            else:
                when = datetime.fromisoformat(value.replace('Z', '+00:00'))
                if 'T' not in value or when.utcoffset() is None or when.microsecond:
                    raise ValueError()
            bounds[key] = when.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
        if len(bounds) == 2 and bounds['from'] >= bounds['to']:
            raise ValueError()
    except (ValueError, OverflowError):
        raise db.Fault(400, 'invalid_filters', '请核对筛选条件、时间范围或分页参数。') from None
    return query, bounds


def read_report(con, raw_query):
    query, bounds = parse_filters(raw_query, 'report')
    if 'account' in query or 'conversation_id' in query:
        return _read_page(con, 'report', query, bounds)

    # Filter on the image count after grouping so text-only questions still count.
    limit = int(query.get('limit', 20))
    rows = con.execute("""
        WITH grouped AS (
            SELECT a.rowid AS n, a.username AS account, COUNT(*) AS questions,
                   COUNT(DISTINCT c.id) AS conversations,
                   COUNT(i.user_message) + SUM((SELECT COUNT(*) FROM chat_image_extras
                                               WHERE user_message=i.user_message)) AS images,
                   MAX(m.created_at) AS latest
            FROM messages m JOIN conversations c ON c.id=m.conversation
            JOIN accounts a ON a.id=c.account
            LEFT JOIN chat_images i ON i.user_message=m.id
            WHERE m.role='user' AND instr(lower(a.username),lower(:q)) > 0
              AND (:start IS NULL OR m.created_at >= :start)
              AND (:end IS NULL OR m.created_at < :end)
            GROUP BY a.rowid HAVING COUNT(i.user_message) >= :images
        ), totals AS (
            SELECT COUNT(*) AS users, COALESCE(SUM(questions),0) AS asked,
                   COALESCE(SUM(images),0) AS photos FROM grouped
        ), page AS (
            SELECT * FROM grouped
            WHERE :cursor IS NULL OR (latest,n) < (SELECT latest,n FROM grouped WHERE n=:cursor)
            ORDER BY latest DESC,n DESC LIMIT :size
        )
        SELECT * FROM totals LEFT JOIN page ON 1 ORDER BY latest DESC,n DESC""",
        dict(q=query.get('q', ''), start=bounds.get('from'), end=bounds.get('to'),
             images=int('images' in query), cursor=int(query.get('cursor', 0)) or None,
             size=limit + 1)).fetchall()
    totals = dict(accounts=rows[0]['users'], questions=rows[0]['asked'], images=rows[0]['photos'])
    fields = ('account', 'questions', 'conversations', 'images', 'latest')
    accounts = [{k: r[k] for k in fields} for r in rows[:limit] if r['n'] is not None]
    cursor = str(rows[limit-1]['n']) if len(rows) > limit else None
    return dict(accounts=accounts, totals=totals, next_cursor=cursor), query


def read_page(con, kind, raw_query):
    return _read_page(con, kind, *parse_filters(raw_query, kind))


def _read_page(con, kind, query, bounds):
    limit = int(query.get('limit', 20))
    report = kind == 'report'
    turns = kind in ('report', 'turns')
    number, timestamp = ('m.rowid', 'm.created_at') if turns else ('l.id', 'l.at')
    filters = ["m.role='user'"] if turns else ['1=1']
    order = f'{number} DESC'
    cursor = int(query.get('cursor', 0)) or None
    params = []
    if report:
        order = 'm.created_at DESC, m.rowid DESC'
        if cursor:
            filters.append('(m.created_at,m.rowid) < (SELECT created_at,rowid FROM messages WHERE rowid=?)')
            params.append(cursor)
            cursor = None
        if 'images' in query:
            filters.append('i.user_message IS NOT NULL')
    for column, operator, value in [('a.username', '=', query.get('account')),
            ('c.id', '=', query.get('conversation_id')), (number, '<', cursor),
            (timestamp, '>=', bounds.get('from')), (timestamp, '<', bounds.get('to'))]:
        if value is not None:
            filters.append(f'{column} {operator} ?')
            params.append(value)
    if turns:
        image_column = db.IMAGE_COLUMNS + ',' if report else ''
        select = f"""SELECT {image_column} m.rowid AS n,a.username AS account,c.id AS conversation_id,
            c.title AS conversation_title,m.id AS uid,m.client_id,m.created_at AS asked,m.content AS question,
            answer.id AS aid,answer.created_at AS answered,answer.content AS reply,d.detail
            FROM messages m JOIN conversations c ON c.id=m.conversation JOIN accounts a ON a.id=c.account
            LEFT JOIN messages answer ON answer.conversation=m.conversation
                 AND answer.client_id=m.client_id AND answer.role='assistant'
            LEFT JOIN feng_shui_details d ON d.answer=answer.id"""
        if report:
            select += ' LEFT JOIN chat_images i ON i.user_message=m.id'
    else:
        select = 'SELECT l.id AS n,a.username AS account,l.at,l.ip FROM chat_logins l JOIN accounts a ON a.id=l.account'
    # Both the page and its attempts come from one WAL snapshot, including during a retry or deletion.
    if not con.in_transaction:
        con.execute('BEGIN')
    rows = con.execute(select + ' WHERE ' + ' AND '.join(filters) + f' ORDER BY {order} LIMIT ?',
                       (*params, limit + 1)).fetchall()
    result = {'next_cursor': str(rows[limit-1]['n']) if len(rows) > limit else None}
    rows = rows[:limit]
    if not turns:
        result['logins'] = [{k: r[k] for k in ('account', 'at', 'ip')} for r in rows]
        return result, query
    attempts = {r['uid']: [] for r in rows}
    if rows:
        marks = ','.join('?' for _ in rows)
        for item in con.execute(f"""SELECT t.*, l.at AS login_at,l.ip AS login_ip
                FROM chat_attempts t LEFT JOIN chat_logins l ON l.id=t.login_id
                WHERE t.user_message IN ({marks}) ORDER BY t.id""", tuple(attempts)):
            attempt = {k: item[k] for k in ('started_at','finished_at','response_ms','status','error_code',
                                             'request_ip','login_at','login_ip')}
            attempt['chart'] = json.loads(item['chart_json'])
            attempt['usage'] = json.loads(item['usage_json']) if item['usage_json'] else None
            attempts[item['user_message']].append(attempt)
    result['turns'] = []
    for r in rows:
        turn = {k: r[k] for k in ('account', 'conversation_id', 'conversation_title', 'client_id')}
        turn.update(user={'at': r['asked'], 'content': r['question']},
                    assistant={'at': r['answered'], 'content': r['reply']} if r['aid'] else None,
                    attempts=attempts[r['uid']])
        if report:
            turn['user'].update(db.image_fields(r))
        if r['detail']:
            turn['assistant']['detail'] = r['detail']
        result['turns'].append(turn)
    return result, query
