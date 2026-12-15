"""Independent, immutable chart snapshots and replayable 论道 exchanges."""
from datetime import datetime
import json
import re
import time
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import lab_birth
import lab_store as lab
from luck_periods import BRANCHES, STEMS
from storage import Fault
import usage_meter


SCHEMA = """
CREATE TABLE IF NOT EXISTS dao_sessions (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 title TEXT NOT NULL, mode TEXT NOT NULL, scene TEXT NOT NULL, people TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS dao_history ON dao_sessions(account,updated_at,seq);
CREATE TABLE IF NOT EXISTS dao_turns (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
 session_id TEXT NOT NULL REFERENCES dao_sessions(id) ON DELETE CASCADE,
 client_id TEXT NOT NULL, user TEXT NOT NULL, input_mode TEXT NOT NULL,
 at TEXT NOT NULL, timezone TEXT NOT NULL, created_at TEXT NOT NULL,
 status TEXT NOT NULL, attempt TEXT, lease_until INTEGER, error_code TEXT,
 assistant TEXT, citations TEXT NOT NULL DEFAULT '[]', insights TEXT NOT NULL DEFAULT '{}',
 evidence TEXT NOT NULL DEFAULT '{}', usage TEXT NOT NULL DEFAULT '{}', answered_at TEXT, response_ms INTEGER,
 UNIQUE(session_id,client_id));
CREATE INDEX IF NOT EXISTS dao_history_turns ON dao_turns(session_id,seq);
"""
SESSION = """SELECT s.*, a.username,
 (SELECT count(*) FROM dao_turns t WHERE t.session_id=s.id) AS turn_count
 FROM dao_sessions s JOIN accounts a ON a.id=s.account """
INTERRUPT = """UPDATE dao_turns SET status='failed',error_code='interrupted',attempt=NULL,lease_until=NULL
 WHERE status='running'"""


def initialize(con):
    con.executescript(SCHEMA)


def recover_attempts(con):
    # Invoked once after the single service process binds its listener.
    con.execute(INTERRUPT)


def _pillars(raw):
    if not isinstance(raw, list) or len(raw) not in (3, 4):
        raise Fault(422, 'invalid_pillars', '请填写年、月、日柱，时柱可留空。')
    cols = lab.normalize_pillars(dict(zip(lab.POSITIONS, raw)))
    if not cols:
        raise Fault(422, 'invalid_pillars', '请填写年、月、日柱。')
    y, m, d = cols['year'], cols['month'], cols['day']
    if STEMS.index(m[0]) != (2 * STEMS.index(y[0]) + 2 + (BRANCHES.index(m[1]) - 2) % 12) % 10:
        raise Fault(422, 'invalid_pillars', '月柱与年干不符，请核对五虎遁。')
    if 'hour' in cols:
        h = cols['hour']
        branch = BRANCHES.index(h[1])
        stem = (2 * STEMS.index(d[0]) + branch) % 10
        # As in the GX gate, permit late 子时 when using the next day's hour stem.
        if STEMS.index(h[0]) != stem and not (branch == 0 and STEMS.index(h[0]) == (stem + 2) % 10):
            raise Fault(422, 'invalid_pillars', '时柱与日干不符，请核对五鼠遁。')
    return list(cols.values())


def _person(raw, default_name, saved):
    if not isinstance(raw, dict) or sum(k in raw for k in ('birth', 'pillars', 'profile')) != 1:
        raise Fault(422, 'invalid_person', '请为每人选择一种排盘方式。')
    person = {'name': lab.checked_text(raw.get('name', default_name), 40).strip()}
    profile = None
    if 'pillars' in raw:
        person.update(source='manual', pillars=_pillars(raw['pillars']), gender=raw.get('gender', 'unknown'))
    else:
        if 'birth' in raw:
            profile = lab_birth.test_profile(raw['birth'])
            person.update(source='birth', birth={k: profile[k] for k in lab_birth.FORM})
            pillars = lab.birth_pillars(profile)
        else:
            if raw['profile'] is not True or not saved:
                raise Fault(422, 'missing_profile', '个人档案暂无命盘，请手动填写。')
            profile = json.loads(saved)
            person['source'] = 'saved_profile'
            pillars = lab.saved_pillars(profile)
        if not pillars:
            raise Fault(422, 'invalid_pillars', '未能排出命盘，请核对出生信息或手动填写。')
        person.update(gender=profile.get('gender') or 'unknown', pillars=_pillars(list(pillars.values())))
        # A saved custom chart may disagree with the account birthday. Never use that birthday for 大运.
        if (len(pillars) == 4 and person['gender'] in ('male', 'female')
                and profile.get('hour_known') and pillars == lab.birth_pillars(profile)):
            fields = ('calendar', 'year', 'month', 'day', 'leap_month', 'hour_known', 'hour',
                      'minute', 'gender', 'birth_timezone')
            person['profile'] = {k: profile[k] for k in fields if k in profile} | {'pillars': pillars}
    if person['gender'] not in ('male', 'female', 'unknown'):
        raise Fault(422, 'invalid_gender', '请选择男命、女命或未知。')
    return person


def preview(con, account, body):
    profile = con.execute('SELECT profile FROM accounts WHERE id=?', (account,)).fetchone()
    entry = _person(body, '本盘', profile[0])
    return {k: entry[k] for k in ('pillars', 'gender', 'source')}


def _session(con, account, sid, all_users=False):
    sql = SESSION + 'WHERE s.id=?'
    row = con.execute(sql, (sid,)) if all_users else con.execute(sql + ' AND s.account=?', (sid, account))
    session = row.fetchone()
    if session is None:
        raise Fault(404, 'session_not_found', '未找到该论道。')
    return session


def _public_session(row, *, editable=False):
    result = {k: row[k] for k in ('id', 'username', 'title', 'mode', 'scene', 'created_at', 'updated_at', 'turn_count')}
    fields = ('name', 'gender', 'pillars', 'source') + (('birth',) if editable else ())
    result['people'] = [{k: p[k] for k in fields if k in p} for p in json.loads(row['people'])]
    return result


def _public_turn(row, export=False):
    result = {k: row[k] for k in ('id', 'session_id', 'client_id', 'user', 'assistant', 'input_mode',
                                   'at', 'timezone', 'created_at', 'answered_at', 'status', 'error_code', 'response_ms')}
    for k in ('citations', 'usage', 'insights'):
        result[k] = json.loads(row[k])
    evidence = json.loads(row['evidence'])
    result['display'] = evidence.get('display', {})
    if export:
        result['evidence'] = evidence
    return result


def get_session(con, account, sid, *, all_users=False, export=False):
    row = _session(con, account, sid, all_users)
    turns = con.execute('SELECT * FROM dao_turns WHERE session_id=? ORDER BY seq', (sid,))
    return {'session': _public_session(row, editable=not export and row['account'] == account),
            'turns': [_public_turn(r, export) for r in turns]}


def list_sessions(con, account, *, all_users=False, cursor=None, limit=30, mode=None):
    if not re.fullmatch(r'[1-9][0-9]?|100', str(limit)):
        raise Fault(422, 'invalid_page', '分页参数无效。')
    limit = int(limit)
    where, args = (' WHERE 1', ()) if all_users else (' WHERE s.account=?', (account,))
    if mode is not None:
        if mode not in ('basic', 'pair'):
            raise Fault(422, 'invalid_mode', '请选择论道模式。')
        where += ' AND s.mode=?'
        args += (mode,)
    total = con.execute('SELECT count(*) FROM dao_sessions s' + where, args).fetchone()[0]
    if cursor is not None:
        match = re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z)_([0-9]{1,19})', str(cursor))
        if not match or not 0 < int(match[2]) < 2**63:
            raise Fault(422, 'invalid_page', '分页参数无效。')
        where += ' AND (s.updated_at,s.seq)<(?,?)'
        args += (match[1], int(match[2]))
    rows = con.execute(SESSION + where + ' ORDER BY s.updated_at DESC,s.seq DESC LIMIT ?', (*args, limit+1)).fetchall()
    follow = None
    if len(rows) > limit:
        last = rows[limit-1]
        follow = last['updated_at'] + '_' + str(last['seq'])
    return {'sessions': [_public_session(r) for r in rows[:limit]], 'total': total, 'next_cursor': follow}


def create_session(con, account, body):
    mode, scene = body.get('mode'), body.get('scene', 'general')
    if mode not in ('basic', 'pair') or scene not in ('general', 'partners', 'team'):
        raise Fault(422, 'invalid_mode', '请核对论道模式与场景。')
    raw = body.get('people')
    if not isinstance(raw, list) or len(raw) != (1 if mode == 'basic' else 2):
        raise Fault(422, 'invalid_people', '基础论道需要一人，合盘需要两人。')
    with con:
        con.execute('BEGIN IMMEDIATE')
        owner = con.execute('SELECT profile FROM accounts WHERE id=?', (account,)).fetchone()
        if owner is None:
            raise Fault(401, 'session_expired', '请重新登录。')
        people = [_person(p, name, owner[0]) for p, name in zip(raw, ('甲方', '乙方'))]
        if len(people) == 2 and people[0]['name'] == people[1]['name']:
            raise Fault(422, 'duplicate_name', '请用不同代号区分双方。')
        default = ' · '.join(p['name'] for p in people) + (' 合盘' if mode == 'pair' else ' 论道')
        title = lab.checked_text(body.get('title', default), 160).strip()
        sid, now = str(uuid4()), lab.activity_time()
        con.execute('INSERT INTO dao_sessions(id,account,title,mode,scene,people,created_at,updated_at) '
                    'VALUES(?,?,?,?,?,?,?,?)', (sid, account, title, mode, scene, lab.encoded(people), now, now))
        return get_session(con, account, sid)


def update_title(con, account, sid, body):
    title = lab.checked_text(body.get('title'), 160).strip()
    with con:
        con.execute('BEGIN IMMEDIATE')
        _session(con, account, sid)
        con.execute('UPDATE dao_sessions SET title=?,updated_at=? WHERE id=?', (title, lab.activity_time(), sid))
        return get_session(con, account, sid)


def _observation(body, prior):
    try:
        zone = ZoneInfo(body.get('timezone', prior['timezone'] if prior else 'Asia/Shanghai'))
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        raise Fault(422, 'invalid_timezone', '请选择有效的观测时区。') from None
    try:
        value = body.get('at', prior['at'] if prior else None)
        if 'at' not in body and not prior:
            return datetime.now(zone), zone
        at = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if at.tzinfo is None:
            raise ValueError
        return at.astimezone(zone), zone
    except (ValueError, AttributeError, OverflowError):
        raise Fault(422, 'invalid_at', '请提供包含时区偏移的观测时间。') from None


def send_turn(con, account, sid, body, *, check_access=None):
    content = lab.checked_text(body.get('content'), 6000).strip()
    client = lab.identity_key(body, required=True)
    attempt = str(uuid4())
    with con:
        con.execute('BEGIN IMMEDIATE')
        if check_access:
            check_access(con)
        session = _session(con, account, sid)
        prior = con.execute('SELECT * FROM dao_turns WHERE session_id=? AND client_id=?', (sid, client)).fetchone()
        at, zone = _observation(body, prior)
        method = body.get('input_mode', prior['input_mode'] if prior else 'text')
        if method not in ('text', 'voice', 'mixed'):
            raise Fault(422, 'invalid_input_mode', '输入方式无效。')
        if prior:
            if (prior['user'], prior['input_mode'], prior['at'], prior['timezone']) != (content, method, at.isoformat(), zone.key):
                raise Fault(409, 'client_conflict', '发送标识已用于另一条消息。')
            if prior['status'] == 'completed':
                return _public_turn(prior)
        now = int(time.time())
        con.execute(INTERRUPT + ' AND session_id=? AND lease_until<=?', (sid, now))
        if con.execute("SELECT 1 FROM dao_turns WHERE session_id=? AND status='running'", (sid,)).fetchone():
            raise Fault(409, 'session_busy', '该论道正在回答，请稍等。')
        if prior and con.execute('SELECT 1 FROM dao_turns WHERE session_id=? AND seq>?', (sid, prior['seq'])).fetchone():
            raise Fault(409, 'turn_superseded', '已有后续对话，请作为新消息发送。')
        tid = prior['id'] if prior else str(uuid4())
        stamp = lab.activity_time()
        if prior:
            con.execute("UPDATE dao_turns SET status='running',attempt=?,lease_until=?,error_code=NULL,"
                        "usage='{}',response_ms=NULL WHERE id=?", (attempt, now + lab.LEASE_SECONDS, tid))
        else:
            con.execute("INSERT INTO dao_turns(id,session_id,client_id,user,input_mode,at,timezone,created_at,status,"
                        "attempt,lease_until) VALUES(?,?,?,?,?,?,?,?,'running',?,?)",
                        (tid, sid, client, content, method, at.isoformat(), zone.key, stamp, attempt, now + lab.LEASE_SECONDS))
        con.execute('UPDATE dao_sessions SET updated_at=? WHERE id=?', (stamp, sid))
        rows = con.execute("SELECT user,assistant,insights FROM dao_turns WHERE session_id=? AND status='completed' "
                           "ORDER BY seq DESC LIMIT 10", (sid,)).fetchall()
        history = [dict(r) | {'insights': json.loads(r['insights'])} for r in reversed(rows)]
        people = json.loads(session['people'])
        for p in people:
            p.pop('birth', None)
            p.setdefault('profile', None)
    started = time.monotonic()
    try:
        with usage_meter.capture_usage() as meter:
            import dao_dialogue
            result = dao_dialogue.answer(people, session['mode'], session['scene'], content, history, at, zone)
            if not isinstance(result['assistant'], str) or not result['assistant'].strip():
                raise Fault(502, 'empty_answer', '模型没有返回正文，请重试。')
        with con:
            con.execute('BEGIN IMMEDIATE')
            if check_access:
                check_access(con)
            _session(con, account, sid)
            end = lab.activity_time()
            written = con.execute("UPDATE dao_turns SET status='completed',assistant=?,citations=?,evidence=?,insights=?,"
                                  "usage=?,answered_at=?,response_ms=?,attempt=NULL,lease_until=NULL WHERE id=? AND attempt=?",
                                  (result['assistant'], lab.encoded(result['citations']), lab.encoded(result['evidence']),
                                   lab.encoded(result['insights']), lab.encoded(meter.summary()), end,
                                   round((time.monotonic() - started)*1000), tid, attempt))
            if written.rowcount != 1:
                raise Fault(409, 'turn_replaced', '本轮已被中断或重试，请刷新。')
            con.execute('UPDATE dao_sessions SET updated_at=? WHERE id=?', (end, sid))
            return _public_turn(con.execute('SELECT * FROM dao_turns WHERE id=?', (tid,)).fetchone())
    except Exception as error:
        with con:
            con.execute("UPDATE dao_turns SET status='failed',error_code=?,usage=?,response_ms=?,attempt=NULL,"
                        "lease_until=NULL WHERE id=? AND attempt=?",
                        (error.code if isinstance(error, Fault) else 'generation_failed', lab.encoded(meter.summary()),
                         round((time.monotonic() - started)*1000), tid, attempt))
        raise
