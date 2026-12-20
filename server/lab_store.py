"""Isolated LLM testing sessions, immutable turn snapshots and text annotations."""
import json
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import advisory
import feng_shui
import lab_birth
import luck_periods
import reading_context
import shape_knowledge
import storage as db
import turn_router
import usage_meter
from storage import Fault


SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_sessions (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, title TEXT NOT NULL,
 base_profile TEXT, birth_profile TEXT, pillars TEXT NOT NULL, chart_source TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, latest_activity TEXT);
CREATE INDEX IF NOT EXISTS lab_sessions_account ON lab_sessions(account,seq);
CREATE TABLE IF NOT EXISTS lab_turns (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
 session_id TEXT NOT NULL REFERENCES lab_sessions(id) ON DELETE CASCADE, client_id TEXT NOT NULL,
 user TEXT NOT NULL, assistant TEXT, status TEXT NOT NULL, attempt TEXT, lease_until INTEGER,
 revision INTEGER NOT NULL, chart_source TEXT NOT NULL, pillars TEXT NOT NULL,
 native_input TEXT, observation TEXT, created_at TEXT NOT NULL, answered_at TEXT,
 citations TEXT, usage TEXT, response_ms INTEGER, error_code TEXT, detail TEXT, detail_kind TEXT NOT NULL DEFAULT 'feng_shui',
 UNIQUE(session_id,client_id), UNIQUE(session_id,id));
CREATE INDEX IF NOT EXISTS lab_turns_revision ON lab_turns(session_id,revision,seq);
CREATE TABLE IF NOT EXISTS lab_anchors (
 session_id TEXT NOT NULL, number INTEGER NOT NULL, turn_id TEXT NOT NULL, role TEXT NOT NULL,
 start INTEGER NOT NULL, end INTEGER NOT NULL, quote TEXT NOT NULL, client_id TEXT, created_at TEXT NOT NULL,
 PRIMARY KEY(session_id,number), UNIQUE(session_id,client_id),
 FOREIGN KEY(session_id,turn_id) REFERENCES lab_turns(session_id,id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS lab_comments (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, session_id TEXT NOT NULL,
 turn_id TEXT NOT NULL, content TEXT NOT NULL, refs TEXT NOT NULL, client_id TEXT, created_at TEXT NOT NULL, edited_at TEXT,
 UNIQUE(session_id,client_id),
 FOREIGN KEY(session_id,turn_id) REFERENCES lab_turns(session_id,id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS lab_comments_session ON lab_comments(session_id,seq);
"""
SESSION_SELECT = """
SELECT s.*, a.username,
 (SELECT count(*) FROM lab_turns WHERE session_id=s.id) AS turn_count,
 (SELECT count(*) FROM lab_comments WHERE session_id=s.id) AS comment_count,
 (SELECT substr(user,1,80) FROM lab_turns WHERE session_id=s.id ORDER BY seq LIMIT 1) AS first_question
FROM lab_sessions s JOIN accounts a ON a.id=s.account
"""
LEASE_SECONDS = 600
POSITIONS = ('year', 'month', 'day', 'hour')


def initialize(con):
    import dao_store
    dao_store.initialize(con)
    con.executescript(SCHEMA)
    turn_columns = {r[1] for r in con.execute('PRAGMA table_info(lab_turns)')}
    if 'detail' not in turn_columns:
        con.execute('ALTER TABLE lab_turns ADD COLUMN detail TEXT')
    if 'detail_kind' not in turn_columns:
        con.execute("ALTER TABLE lab_turns ADD COLUMN detail_kind TEXT NOT NULL DEFAULT 'feng_shui'")
    if 'edited_at' not in {r[1] for r in con.execute('PRAGMA table_info(lab_comments)')}:
        con.execute('ALTER TABLE lab_comments ADD COLUMN edited_at TEXT')
    session_columns = {r[1] for r in con.execute('PRAGMA table_info(lab_sessions)')}
    if 'birth_profile' not in session_columns:
        con.execute('ALTER TABLE lab_sessions ADD COLUMN birth_profile TEXT')
    if 'latest_activity' not in session_columns:
        con.execute('ALTER TABLE lab_sessions ADD COLUMN latest_activity TEXT')
    # Older releases only recorded whole seconds. Prefer annotations over their
    # source turn on a tie. All new writes record the exact target atomically.
    for row in con.execute('SELECT id,updated_at,revision FROM lab_sessions WHERE latest_activity IS NULL'):
        sid = row['id']
        last = con.execute("""
            SELECT 'turn' AS type,id AS turn_id,NULL AS comment_id,NULL AS number,
                   coalesce(answered_at,created_at) AS at,0 AS priority,seq FROM lab_turns WHERE session_id=?
            UNION ALL SELECT 'anchor',turn_id,NULL,number,created_at,1,number FROM lab_anchors WHERE session_id=?
            UNION ALL SELECT 'comment',turn_id,id,NULL,created_at,2,seq FROM lab_comments WHERE session_id=?
            ORDER BY at DESC,priority DESC,seq DESC LIMIT 1
            """,(sid,sid,sid)).fetchone()
        if last and last['at'] >= row['updated_at']:
            event = {key:last[key] for key in ('type','turn_id','comment_id','number')}
        else:
            event = {'type':'chart' if row['revision'] > 1 else 'created'}
        con.execute('UPDATE lab_sessions SET latest_activity=? WHERE id=?',(encoded(event),sid))


def activity_time():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def touch_session(con, sid, kind, **target):
    at = activity_time()
    con.execute('UPDATE lab_sessions SET updated_at=?,latest_activity=? WHERE id=?',
                (at,encoded({'type':kind, **target}),sid))
    return at


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def identity_key(body, required=False):
    value = body.get('client_id')
    if value is None and not required:
        return None
    if not isinstance(value, str) or not re.fullmatch('[A-Za-z0-9._:-]{1,80}', value):
        raise Fault(422, 'invalid_client_id', '发送标识无效。')
    return value


def checked_text(value, length):
    if not isinstance(value, str) or not value.strip() or len(value) > length:
        raise Fault(422, 'invalid_text', '请检查内容和长度。')
    try:
        value.encode('utf-8')
    except UnicodeError:
        raise Fault(422, 'invalid_text', '内容包含无效字符。') from None
    return value


def normalize_pillars(raw):
    if not isinstance(raw, dict) or raw.keys() - set(POSITIONS):
        raise Fault(422, 'invalid_pillars', '请输入年、月、日柱，时柱可留空。')
    result = {k: raw[k] for k in POSITIONS if raw.get(k) not in ('', None)}
    if result and (set(POSITIONS[:3]) - result.keys() or not all(map(reading_context.valid_pillar, result.values()))):
        raise Fault(422, 'invalid_pillars', '请核对年、月、日柱及可选的时柱，每项应为六十甲子中的干支。')
    return result


def manual_profile(body):
    # A manually selected chart has no birthday or place, even if it matches the account.
    gender = body.get('gender', '')
    if gender not in ('', 'male', 'female'):
        raise Fault(422, 'invalid_gender', '请选择本次排运性别。')
    return {'gender': gender} if gender else None


def civil_pillars(local):
    # Same sect-1 civil day used by CalendarResources/guigui-calendar.js: 23:00 opens the next day.
    periods = reading_context.calendar_periods(local)
    if not periods:
        return {}
    day_index = (local.date() - date(2000, 1, 7)).days + int(local.hour == 23)
    hour_branch = ((local.hour + 1) // 2) % 12
    return {'year': periods['year'][0], 'month': periods['month'][0],
            'day': luck_periods.CYCLE[day_index % 60],
            'hour': luck_periods.STEMS[(2 * (day_index % 5) + hour_branch) % 10] + luck_periods.BRANCHES[hour_branch]}


def birth_pillars(profile):
    if not profile:
        return {}
    try:
        known = profile.get('hour_known') is True
        local = reading_context.local_birth_time(profile)
        if local.replace(fold=1).utcoffset() != local.utcoffset():
            return {}
        values = civil_pillars(local)
        if not known:
            values.pop('hour', None)
        return values
    except (KeyError, ValueError, TypeError, OverflowError):
        return {}


def saved_pillars(profile):
    if profile and profile.get('pillars'):
        try:
            saved = normalize_pillars(profile['pillars'])
            if profile.get('hour_known') is False:
                saved.pop('hour', None)
            elif 'hour' not in saved:
                derived = birth_pillars(profile)
                if saved and all(derived.get(k) == v for k,v in saved.items()):
                    return derived
            if saved:
                return saved
        except Fault:
            pass
    return birth_pillars(profile)


def session_row(con, account, sid, all_users=False):
    sql = SESSION_SELECT + 'WHERE s.id=?'
    args = (sid,) if all_users else (sid, account)
    row = con.execute(sql if all_users else sql + ' AND s.account=?', args).fetchone()
    if row is None:
        raise Fault(404, 'session_not_found', '找不到这个测试会话。')
    return row


def public_session(row):
    return {'id': row['id'], 'account_id': row['account'], 'username': row['username'],
            'title': row['title'], 'pillars': json.loads(row['pillars']), 'chart_source': row['chart_source'],
            'revision': row['revision'], 'created_at': row['created_at'], 'updated_at': row['updated_at'],
            'turn_count': row['turn_count'], 'comment_count': row['comment_count'],
            'first_question': row['first_question'] or '',
            'latest_activity': {'turn_id':None, 'comment_id':None, 'number':None} | json.loads(row['latest_activity'])}


def public_turn(row):
    result = {k: row[k] for k in ('id','session_id','client_id','user','assistant','detail','status','revision',
                                  'chart_source','created_at','answered_at','response_ms','error_code')}
    for key, default in (('pillars', {}), ('citations', []), ('usage', None), ('native_input', None), ('observation', None)):
        result[key] = json.loads(row[key]) if row[key] is not None else default
    if row['status'] == 'running' and row['lease_until'] <= time.time():
        result.update(status='failed', error_code='interrupted')
    return result


def public_anchor(row):
    return {k: row[k] for k in ('number','session_id','turn_id','role','start','end','quote','created_at')}


def public_comment(row):
    return {k: row[k] for k in ('id','session_id','turn_id','content','created_at','edited_at')} | {'refs': json.loads(row['refs'])}


def list_sessions(con, account, *, all_users=False, cursor=None, limit=30):
    try:
        limit = int(limit)
        if not 1 <= limit <= 100:
            raise ValueError
    except (ValueError, TypeError):
        raise Fault(422, 'invalid_page', '分页参数无效。') from None
    where = ' WHERE 1' if all_users else ' WHERE s.account=?'
    args = () if all_users else (account,)
    total = con.execute('SELECT count(*) FROM lab_sessions s' + where, args).fetchone()[0]
    # Strip Z before comparing old second-precision and new sub-second UTC values.
    if cursor is not None:
        match = re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{6})?)_(\d{1,19})', str(cursor))
        if not match or not 0 < int(match[2]) < 2**63:
            raise Fault(422, 'invalid_page', '分页参数无效。')
        where += " AND (rtrim(s.updated_at,'Z'),s.seq)<(?,?)"
        args += (match[1], int(match[2]))
    rows = con.execute(SESSION_SELECT + where + " ORDER BY rtrim(s.updated_at,'Z') DESC,s.seq DESC LIMIT ?",
                       (*args, limit+1)).fetchall()
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit-1]
        next_cursor = last['updated_at'].removesuffix('Z') + '_' + str(last['seq'])
    return {'sessions': [public_session(r) for r in rows[:limit]], 'total':total, 'next_cursor':next_cursor}


def get_session(con, account, sid, *, all_users=False):
    row = session_row(con, account, sid, all_users)
    session = public_session(row)
    if row['account'] == account and row['birth_profile']:
        birth = json.loads(row['birth_profile'])
        if row['chart_source'] == 'manual':
            session['gender'] = birth['gender']
        else:
            session['birth'] = {k:birth[k] for k in lab_birth.FORM}
    return {'session': session,
            'turns': [public_turn(r) for r in con.execute('SELECT * FROM lab_turns WHERE session_id=? ORDER BY seq',(sid,))],
            'anchors': [public_anchor(r) for r in con.execute('SELECT * FROM lab_anchors WHERE session_id=? ORDER BY number',(sid,))],
            'comments': [public_comment(r) for r in con.execute('SELECT * FROM lab_comments WHERE session_id=? ORDER BY seq',(sid,))]}


def create_session(con, account, body=None):
    body = body or {}
    title = checked_text(body.get('title', '新测试会话'), 160).strip()
    sid = str(uuid.uuid4())
    with con:
        con.execute('BEGIN IMMEDIATE')
        profile_raw = con.execute('SELECT profile FROM accounts WHERE id=?', (account,)).fetchone()
        if profile_raw is None:
            raise Fault(401, 'session_expired', '请重新登录。')
        profile = json.loads(profile_raw[0]) if profile_raw[0] else None
        original = saved_pillars(profile)
        if profile and original:
            profile['pillars'] = original
        pillars = normalize_pillars(body['pillars']) if 'pillars' in body else original
        source = ('manual' if 'pillars' in body else 'saved_profile') if pillars else 'empty'
        manual = manual_profile(body) if source == 'manual' else None
        now = activity_time()
        con.execute('INSERT INTO lab_sessions(id,account,title,base_profile,birth_profile,pillars,chart_source,created_at,updated_at,latest_activity) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?)', (sid,account,title,encoded(profile),encoded(manual) if manual else None,
                                                    encoded(pillars),source,now,now,encoded({'type':'created'})))
        return get_session(con, account, sid)


def clear_expired(con, sid):
    con.execute("UPDATE lab_turns SET status='failed',error_code='interrupted',attempt=NULL,lease_until=NULL "
                "WHERE session_id=? AND status='running' AND lease_until<=?", (sid,int(time.time())))


def recover_attempts(con):
    """The single service process calls this after successfully binding its listener."""
    import dao_store
    dao_store.recover_attempts(con)
    con.execute("UPDATE lab_turns SET status='failed',error_code='interrupted',attempt=NULL,lease_until=NULL "
                "WHERE status='running'")


def assert_idle(con, sid):
    clear_expired(con, sid)
    if con.execute("SELECT 1 FROM lab_turns WHERE session_id=? AND status='running'", (sid,)).fetchone():
        raise Fault(409, 'session_busy', '该会话正在生成回答，请稍后再试。')


def update_title(con, account, sid, body):
    title = checked_text(body.get('title'), 160).strip()
    with con:
        con.execute('BEGIN IMMEDIATE')
        row = session_row(con, account, sid)
        if title != row['title']:
            con.execute('UPDATE lab_sessions SET title=? WHERE id=?', (title,sid))
            touch_session(con,sid,'title')
        return get_session(con, account, sid)


def update_chart(con, account, sid, body):
    if 'birth' in body and 'pillars' in body:
        raise Fault(422, 'invalid_chart', '请只选择一种排盘方式。')
    if 'birth' in body:
        birth = lab_birth.test_profile(body['birth'])
        source = 'birth'
        pillars = birth_pillars(birth)
        if not pillars:
            raise Fault(422, 'invalid_birth', '出生地当地时间不存在或有歧义，请核对时分。')
    else:
        pillars = normalize_pillars(body.get('pillars'))
        source = 'manual' if pillars else 'empty'
        birth = manual_profile(body) if pillars else None
    with con:
        con.execute('BEGIN IMMEDIATE')
        row = session_row(con, account, sid)
        previous_birth = json.loads(row['birth_profile']) if row['birth_profile'] else None
        if row['chart_source'] != source or json.loads(row['pillars']) != pillars or previous_birth != birth:
            assert_idle(con, sid)
            con.execute('UPDATE lab_sessions SET pillars=?,chart_source=?,birth_profile=?,revision=revision+1 WHERE id=?',
                        (encoded(pillars),source,encoded(birth) if birth else None,sid))
            touch_session(con,sid,'chart')
        return get_session(con, account, sid)


def chart_input(profile, pillars, source, zone, now, *, manual_gender=''):
    if not pillars:
        return (profile if source == 'saved_profile' else None), None, None
    has_birth = source in ('saved_profile','birth') and bool(profile)
    active = (dict(profile) if has_birth else {}) | {
        'pillars': pillars, 'hour_known': 'hour' in pillars}
    if source == 'manual' and manual_gender:
        active['gender'] = manual_gender
    if 'hour' not in pillars:
        return active, None, None
    native = {'schema':'core-yongshen-input-0.1','input_origin':'external_pillars','pillars':pillars,'samples':[]}
    if not has_birth or birth_pillars(profile) != pillars:
        return active, native, None
    flow = civil_pillars(now.astimezone(zone))
    schedule = luck_periods.timeline(active, now)
    if not (flow and schedule):
        return active, native, None
    current = schedule['current']
    flow['luck'] = current['pillar'] if current else None
    native['samples'].append({'at':db.stamp(now.timestamp()),'pillars':flow})
    local = now.astimezone(zone)
    # A short upper bound also covers civil clock transitions. Near such a change,
    # check each minute (current IANA civil transitions are minute-aligned).
    next_minute = now.replace(second=0,microsecond=0) + timedelta(minutes=1)
    end = now + timedelta(minutes=5)
    for i in range(5):
        boundary = next_minute + timedelta(minutes=i)
        wall = boundary.astimezone(zone)
        if wall.utcoffset() != local.utcoffset() or wall.date()!=local.date() or (wall.hour+1)//2 != (local.hour+1)//2:
            end = min(end, boundary)
            break
    for kind in ('year','month'):
        end = min(end, datetime.fromtimestamp(reading_context.TERM_TIMES[reading_context.calendar_periods(now)[kind][2]], timezone.utc))
    end = min(end, datetime.fromisoformat(current['ends_before'] if current else schedule['first_starts_at']))
    return active, native, {'timezone':zone.key,'valid_until':db.stamp(end.timestamp())}


def test_memory(con, sid, revision, before):
    rows = con.execute("SELECT user,coalesce(assistant || char(10) || detail,assistant) AS assistant,created_at,answered_at "
                       "FROM lab_turns WHERE session_id=? AND revision=? "
                       "AND status='completed' AND seq<? ORDER BY seq DESC LIMIT 40", (sid,revision,before))
    pairs = []
    used = 0
    for row in rows:
        pair = [{'role':role,'content':value,'at':at,'thread':sid,'is_current':True} for role,value,at in (
            ('user',row['user'],row['created_at']), ('assistant',row['assistant'],row['answered_at']))]
        cost = sum(len(m['content']) + 96 for m in pair)
        if used + cost > 48000 and pairs:
            break
        used += cost
        pairs.append(pair)
    return {'archive': [message for pair in reversed(pairs) for message in pair]}


# A test turn can be about the selected subject, even when described as 他 or 她.
# A different birthday in chat must not silently replace this session's chart.
_FOUR_IN_CHAT = re.compile(r'(?:[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥][年月日时，、,\s]*){4}')


def chart_reference(content, memory, profile, source):
    if source not in ('manual', 'birth'):
        return None
    saved = profile['pillars']
    for question in [content, *(m['content'] for m in reversed(memory['archive']) if m['role']=='user')]:
        if shape_knowledge.text_task(question):
            continue
        four = _FOUR_IN_CHAT.search(question)
        if four and (re.search(r'四柱|八字|8字|命盘',question) or not re.search(r'流月|节气|流年',question)):
            text = re.sub(r'[年月日时，、,\s]', '', four[0])
            return 'selected' if text == ''.join(saved.get(k,'') for k in POSITIONS) else 'different'
        birth = advisory.BIRTH_DATE.search(question)
        if birth and re.search(r'生辰|出生|生人|生日|农历|阴历|生于|生的',question):
            # Dates mentioned in a question are only checked against the visible
            # chart. They never supply a hidden profile, a location or a luck cycle.
            y, leap, m, d = birth.groups()
            if not (m.isdecimal() and d.isdecimal()):
                return 'different'
            time_hint = re.match(r'\s*(凌晨|上午|下午|晚上|中午)?\s*(\d{1,2})(?:点|时|[:：])(\d{1,2})?',question[birth.end():])
            h = int(time_hint[2]) if time_hint else 12
            if time_hint and time_hint[1] in ('下午','晚上') and h < 12:
                h += 12
            if time_hint and time_hint[1] == '凌晨' and h == 12:
                h = 0
            candidate = birth_pillars(dict(year=int(y),month=int(m),day=int(d),leap_month=bool(leap),
                calendar='lunar' if re.search(r'农历|阴历',birth[0]) else 'solar', hour_known=bool(time_hint),
                hour=h,minute=int(time_hint[3] or 0) if time_hint else 0,
                birth_timezone=profile.get('birth_timezone','Asia/Shanghai')))
            return 'selected' if candidate and all(saved.get(k)==v for k,v in candidate.items()) else 'different'
        if re.search(r'已保存|上方|顶部|页面|本次八字|当前测试盘|我的(?:盘|八字|生辰)',question):
            break
    return 'selected'


def send_turn(con, account, sid, body, *, check_access=None):
    content = checked_text(body.get('content'), 6000).strip()
    client = identity_key(body, required=True)
    try:
        zone = ZoneInfo(body.get('timezone', 'Asia/Shanghai'))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise Fault(422, 'invalid_timezone', '观测时区无效。') from None
    attempt = str(uuid.uuid4())
    with con:
        con.execute('BEGIN IMMEDIATE')
        if check_access:
            check_access(con)
        session = session_row(con, account, sid)
        prior = con.execute('SELECT * FROM lab_turns WHERE session_id=? AND client_id=?', (sid,client)).fetchone()
        if prior:
            if prior['user'] != content:
                raise Fault(409, 'client_conflict', '同一发送标识已经用于其他内容。')
            if prior['status'] == 'completed':
                return public_turn(prior)
            if prior['revision'] != session['revision']:
                raise Fault(409, 'chart_changed', '当时的命盘已更新，请作为新消息发送。')
        assert_idle(con, sid)
        if prior and con.execute('SELECT 1 FROM lab_turns WHERE session_id=? AND seq>? LIMIT 1',
                                 (sid,prior['seq'])).fetchone():
            raise Fault(409, 'turn_superseded', '后续轮次已经开始，请作为新消息发送。')
        now = datetime.now(timezone.utc)
        source = session['chart_source']
        raw_profile = session['base_profile'] if source == 'saved_profile' else session['birth_profile']
        selected = json.loads(raw_profile) if raw_profile else {}
        profile, native, observation = chart_input(selected, json.loads(session['pillars']), source, zone, now,
                                                  manual_gender=selected.get('gender','') if source == 'manual' else '')
        tid = prior['id'] if prior else str(uuid.uuid4())
        deadline = int(now.timestamp()) + LEASE_SECONDS
        if prior:
            con.execute("UPDATE lab_turns SET status='running',attempt=?,lease_until=?,error_code=NULL,"
                        "native_input=?,observation=? WHERE id=?",
                        (attempt,deadline,encoded(native),encoded(observation),tid))
        else:
            con.execute("INSERT INTO lab_turns(id,session_id,client_id,user,status,attempt,lease_until,revision,chart_source,"
                        "pillars,native_input,observation,created_at) VALUES(?,?,?,?,'running',?,?,?,?,?,?,?,?)",
                        (tid,sid,client,content,attempt,deadline,session['revision'],session['chart_source'],session['pillars'],
                         encoded(native),encoded(observation),db.stamp(now.timestamp())))
        if not session['turn_count'] and session['title'] == '新测试会话':
            con.execute('UPDATE lab_sessions SET title=? WHERE id=?',(content[:32],sid))
        touch_session(con,sid,'turn',turn_id=tid)
        seq = con.execute('SELECT seq FROM lab_turns WHERE id=?',(tid,)).fetchone()[0]
        memory = test_memory(con,sid,session['revision'],seq)
        previous = con.execute("SELECT user AS question,CASE WHEN detail_kind='feng_shui' THEN detail END AS detail "
                               "FROM lab_turns WHERE session_id=? AND revision=? "
                               "AND status='completed' AND seq<? ORDER BY seq DESC LIMIT 1",
                               (sid,session['revision'],seq)).fetchone()
    started = time.monotonic()
    try:
        with usage_meter.capture_usage() as meter:
            detail = None
            detail_kind = 'professional'
            last_layout = dict(previous) if previous and previous['detail'] else None
            if feng_shui.select(content, last_layout) and not feng_shui.text_agreement(memory):
                text = feng_shui.Request()
            else:
                delivery = turn_router.ReadingDelivery(lambda _: None)
                text, citations = advisory.answer(content, memory, profile, native,
                    on_delta=delivery.delta, on_reading=delivery.begin,
                    observation_context=observation or {'timezone':zone.key}, username=session['username'],
                    test_chart=chart_reference(content,memory,profile,session['chart_source']))
                text, detail = delivery.finish(content, text)
            if isinstance(text, feng_shui.Request):
                detail_kind = 'feng_shui'
                text, citations, detail = feng_shui.answer(content, memory)
            elif isinstance(text, shape_knowledge.MechanismRequest):
                text, detail = turn_router.local_display(shape_knowledge.explain(text.topic, content))
                citations = []
            if not isinstance(text, str) or not text.strip():
                raise Fault(502, 'empty_answer', '模型没有返回正文，请重试。')
        with con:
            con.execute('BEGIN IMMEDIATE')
            if check_access:
                check_access(con)
            session_row(con, account, sid)
            at = db.stamp()
            written = con.execute("UPDATE lab_turns SET assistant=?,detail=?,detail_kind=?,citations=?,usage=?,answered_at=?,response_ms=?,"
                                  "status='completed',attempt=NULL,lease_until=NULL WHERE id=? AND attempt=?",
                                  (text,detail,detail_kind,encoded(citations),encoded(meter.summary()),at,round((time.monotonic()-started)*1000),tid,attempt))
            if written.rowcount != 1:
                raise Fault(409, 'turn_replaced', '此轮已被重试，请刷新。')
            touch_session(con,sid,'turn',turn_id=tid)
            return public_turn(con.execute('SELECT * FROM lab_turns WHERE id=?',(tid,)).fetchone())
    except Exception as error:
        with con:
            con.execute("UPDATE lab_turns SET status='failed',error_code=?,attempt=NULL,lease_until=NULL,"
                        "usage=?,response_ms=? WHERE id=? AND attempt=?",
                        (error.code if isinstance(error, Fault) else 'generation_failed',
                         encoded(meter.summary()),round((time.monotonic()-started)*1000),tid,attempt))
        raise


def owned_turn(con, account, sid, tid):
    session_row(con, account, sid)
    if not isinstance(tid, str):
        raise Fault(422, 'invalid_turn', '请指定一轮测试对话。')
    turn = con.execute('SELECT * FROM lab_turns WHERE session_id=? AND id=?', (sid,tid)).fetchone()
    if turn is None:
        raise Fault(404, 'turn_not_found', '找不到这轮测试对话。')
    return turn


def add_anchor(con, account, sid, body):
    client = identity_key(body)
    role = body.get('role')
    start, end, quote = body.get('start'), body.get('end'), body.get('quote')
    if role not in ('user','assistant') or type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise Fault(422, 'invalid_selection', '请选择同一条消息内的文字。')
    if not isinstance(quote,str) or not quote:
        raise Fault(422,'invalid_selection','没有选取文字。')
    with con:
        con.execute('BEGIN IMMEDIATE')
        turn = owned_turn(con,account,sid,body.get('turn_id'))
        data = (turn[role] or '').encode('utf-16-le')
        try:
            if end > len(data)//2 or data[2*start:2*end].decode('utf-16-le') != quote:
                raise ValueError
        except (ValueError, UnicodeError):
            raise Fault(422, 'invalid_selection', '选区和原文不一致，请重新选择。') from None
        if client:
            existing = con.execute('SELECT * FROM lab_anchors WHERE session_id=? AND client_id=?',(sid,client)).fetchone()
            if existing:
                if (existing['turn_id'],existing['role'],existing['start'],existing['end']) != (turn['id'],role,start,end):
                    raise Fault(409,'client_conflict','此标注标识已使用。')
                return public_anchor(existing)
        existing = con.execute('SELECT * FROM lab_anchors WHERE session_id=? AND turn_id=? AND role=? AND start=? AND end=?',
                               (sid,turn['id'],role,start,end)).fetchone()
        if existing:
            return public_anchor(existing)
        number = con.execute('SELECT coalesce(max(number),0)+1 FROM lab_anchors WHERE session_id=?',(sid,)).fetchone()[0]
        at = db.stamp()
        con.execute('INSERT INTO lab_anchors(session_id,number,turn_id,role,start,end,quote,client_id,created_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?)',(sid,number,turn['id'],role,start,end,quote,client,at))
        touch_session(con,sid,'anchor',turn_id=turn['id'],number=number)
        return public_anchor(con.execute('SELECT * FROM lab_anchors WHERE session_id=? AND number=?',(sid,number)).fetchone())


def comment_refs(con, sid, refs):
    if not isinstance(refs,list) or len(refs)>256 or any(type(n) is not int or not 0<n<2**63 for n in refs):
        raise Fault(422,'invalid_refs','请使用本测试会话内的标注序号。')
    refs = list(dict.fromkeys(refs))
    if refs:
        params = ','.join('?' for _ in refs)
        count = con.execute('SELECT count(*) FROM lab_anchors WHERE session_id=? AND number IN ('+params+')',
                            (sid,*refs)).fetchone()[0]
        if count != len(refs):
            raise Fault(422,'invalid_refs','引用的标注在本会话中不存在。')
    return refs


def update_comment(con, account, sid, cid, body):
    text = checked_text(body.get('content'), 16000)
    with con:
        con.execute('BEGIN IMMEDIATE')
        session_row(con, account, sid)
        row = con.execute('SELECT * FROM lab_comments WHERE session_id=? AND id=?',(sid,cid)).fetchone()
        if row is None:
            raise Fault(404, 'comment_not_found', '找不到这条评注。')
        refs = comment_refs(con, sid, body.get('refs', json.loads(row['refs'])))
        if (row['content'],json.loads(row['refs'])) == (text,refs):
            return public_comment(row)
        at = touch_session(con,sid,'comment',turn_id=row['turn_id'],comment_id=cid)
        con.execute('UPDATE lab_comments SET content=?,refs=?,edited_at=? WHERE id=?',(text,encoded(refs),at,cid))
        return public_comment(con.execute('SELECT * FROM lab_comments WHERE id=?',(cid,)).fetchone())


def add_comment(con, account, sid, body):
    text = checked_text(body.get('content'), 16000)
    client = identity_key(body)
    with con:
        con.execute('BEGIN IMMEDIATE')
        turn = owned_turn(con,account,sid,body.get('turn_id'))
        refs = comment_refs(con, sid, body.get('refs', []))
        if client:
            existing = con.execute('SELECT * FROM lab_comments WHERE session_id=? AND client_id=?',(sid,client)).fetchone()
            if existing:
                if (existing['turn_id'],existing['content'],json.loads(existing['refs'])) != (turn['id'],text,refs):
                    raise Fault(409,'client_conflict','此评注标识已使用。')
                return public_comment(existing)
        cid = str(uuid.uuid4())
        at = touch_session(con,sid,'comment',turn_id=turn['id'],comment_id=cid)
        con.execute('INSERT INTO lab_comments(id,session_id,turn_id,content,refs,client_id,created_at) VALUES(?,?,?,?,?,?,?)',
                    (cid,sid,turn['id'],text,encoded(refs),client,at))
        return public_comment(con.execute('SELECT * FROM lab_comments WHERE id=?',(cid,)).fetchone())
