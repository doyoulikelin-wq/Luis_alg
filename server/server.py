#!/usr/bin/env python3
import collections
import contextlib
import datetime
import hashlib
import json
import os
import re
import select
import socket
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
import advisory
import advisory_days
import advisory_routing
from advisory_prompts import SPIRITS
import identity
import luck_periods
import lab_api
import lab_store
import materials
import user_insights
import impressions
import impression_insight
import memory_events
import admin_chat
import model_pool
import chat_images
import image_chart
import dialogue_view
import dao_context
import admin_view
import usage_meter
import shape_context
import ripple_chat
import turn_router
import storage as db
import streaming
from storage import Fault

PREFIX='/guigui/api/v1'
ADMIN_PATH = PREFIX + '/admin'
REPORT_COOKIE = '__Secure-guigui_report'
ID=r'[0-9a-fA-F-]{36}'
CLIENT_ID = r'[a-zA-Z0-9._:-]{1,80}'
LOCKS=[threading.Lock() for _ in range(67)]
BACKGROUND_LOCK = threading.Lock()
BACKGROUND_TURNS = {}
# App and research share one provider budget. Keep two slots available to the App.
MODEL_LIMIT = 8
SLOTS = threading.BoundedSemaphore(MODEL_LIMIT)
LAB_SLOTS = threading.BoundedSemaphore(MODEL_LIMIT - 2)
AUTH_SLOTS=threading.BoundedSemaphore(3)
RATE_LOCK=threading.Lock(); ATTEMPTS={}

def required(value, key, length=4096):
    s=value.get(key)
    if not isinstance(s,str) or not s.strip() or len(s)>length:raise Fault(400,'invalid_input','请核对输入字段。')
    return s


def rate(key, *, check_only=False, limit=12):
    now=time.monotonic()
    with RATE_LOCK:
        if len(ATTEMPTS)>2048:
            for k in list(ATTEMPTS):
                if ATTEMPTS[k][-1]<now-60:ATTEMPTS.pop(k)
        attempts=ATTEMPTS.pop(key,collections.deque())
        while attempts and attempts[0]<now-60:attempts.popleft()
        limited=len(attempts)>=limit
        if not check_only and not limited:
            attempts.append(now)
        if attempts:
            ATTEMPTS[key]=attempts
        if limited:
            raise Fault(429,'too_many_attempts','尝试次数过多，请稍后再试。')


def validate_profile(p):
    if not isinstance(p,dict):raise Fault(422,'invalid_profile','请填写出生资料。')
    def invalid(): raise Fault(422,'invalid_profile','请核对历法、日期、出生地与时辰。')
    def integer(k,lo,hi):return type(p.get(k)) is int and lo<=p[k]<=hi
    if p.get('calendar') not in ('lunar','solar') or p.get('gender') not in ('male','female','') or not integer('year',1901,2100) or not integer('month',1,12) or not integer('day',1,31):invalid()
    if type(p.get('leap_month')) is not bool or type(p.get('hour_known')) is not bool:invalid()
    if type(p.get('date_known',True)) is not bool or (p['calendar']=='solar' and p['leap_month']):invalid()
    if p['hour_known'] and (not integer('hour',0,23) or not integer('minute',0,59)):invalid()
    tz=p.get('birth_timezone')
    if tz is None:tz=''
    if not isinstance(tz,str) or len(tz)>80:invalid()
    try:
        zone=ZoneInfo(tz) if tz else datetime.timezone(datetime.timedelta(hours=14))
        if p.get('date_known',True):
            birthday=luck_periods.birth_date(p)
            now=datetime.datetime.now(zone)
            if birthday>now.date():invalid()
            if p['hour_known'] and tz:
                local=datetime.datetime.combine(birthday,datetime.time(p['hour'],p['minute']),zone)
                if local>now or local.astimezone(datetime.timezone.utc).astimezone(zone)!=local:invalid()
    except (KeyError, ValueError, ZoneInfoNotFoundError):invalid()
    keys={'calendar','gender','year','month','day','leap_month','hour_known'}
    if 'date_known' in p:keys.add('date_known')
    if p['hour_known']:keys.update(('hour','minute'))
    result={k:p[k] for k in keys}
    result['birth_timezone']=tz
    result['birthplace']=''
    for name in ('birthplace','birth_country','birth_province','birth_city','birth_district','birth_address'):
        if name not in p:continue
        value=p[name]
        if not isinstance(value,str) or len(value)>256:invalid()
        if name=='birth_country' and value and not re.fullmatch('[A-Z]{2}',value):invalid()
        result[name]=value
    longitude=p.get('birth_longitude')
    if longitude is not None:
        if type(longitude) not in (int,float) or not -180 <= longitude <= 180:
            raise Fault(422,'invalid_profile','出生地经度需为东经正值、西经负值，范围为 -180 至 180。')
        result['birth_longitude']=longitude
    if p.get('pillars') is not None:
        pillars=p['pillars']; expected={'year','month','day'}|({'hour'} if p['hour_known'] else set())
        if not isinstance(pillars,dict) or not expected.issubset(pillars) or not all(isinstance(pillars[k],str) and re.fullmatch('[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]',pillars[k]) for k in expected):invalid()
        result['pillars']={k:pillars[k] for k in expected}
    return result


def session_token(headers):
    auth=headers.get('Authorization','')
    if not auth.startswith('Bearer ') or len(auth)>256:raise Fault(401,'session_required','请先登录。')
    return auth[7:]


def profile_revision(stored):
    return hashlib.sha256((stored or 'null').encode()).hexdigest()


def current_daily_fortune(value, observation, received):
    if not isinstance(value, dict) or set(value) != {'day', 'timezone', 'score', 'suitable', 'avoid'}:
        return None
    zone = advisory.observation_zone(value)
    if zone is None or (observation is not None and advisory.observation_zone(observation) != zone):
        return None
    local = received.astimezone(zone)
    if value['day'] != shape_context.civil_pillars(local)['day'] or type(value['score']) is not int or not 0 <= value['score'] <= 100:
        return None
    for phrases in (value['suitable'], value['avoid']):
        if not isinstance(phrases, list) or len(phrases) != 2 or not all(
                isinstance(item, str) and re.fullmatch(r'[\u3400-\u4dbf\u4e00-\u9fff]{4}', item) for item in phrases):
            return None
    return dict(value, observed_at=local.isoformat())


def conversation_busy():
    return Fault(409,'conversation_busy','上一条消息还在回复中，请稍后重试。')


def _reading_scope(current):
    """Keep only checked dimensions from the personal execution path, never model arguments."""
    if not isinstance(current, dict) or not isinstance(current.get('focus'), list):
        return None
    focus = list(dict.fromkeys(k for k in current['focus']
                               if isinstance(k, str) and k in advisory_routing._READING_FOCUSES))
    if not focus:
        return None
    scope = {'focus': focus}
    if isinstance(current.get('verified'), list):
        scope['verified'] = [k for k in focus if k in current['verified']]
        # Only a single checked civil period can survive a rephrased follow-up.
        target = current.get('period_target')
        if isinstance(target, str) and re.fullmatch(r'[12][0-9]{3}年(?:(?:[1-9]|1[0-2])月)?', target):
            if ('month' if target.endswith('月') else 'year') in scope['verified']:
                scope['period_target'] = target
    return scope


def _prior_reading(con, recent, visible, revision, zone, started_at):
    """Find the newest bound reading within the six completed exchanges."""
    for gap, row in enumerate(recent):
        if row['answer_mode'] == 'tianji':
            # A different revision is a hard stop, not an unbound explanation.
            saved = con.execute("""SELECT r.scope_json,r.timezone,r.revision,t.started_at,
                    t.user_message,t.status,length(m.content) AS short_length
                FROM personal_readings r JOIN messages m ON m.id=r.answer
                JOIN chat_attempts t ON t.id=r.attempt WHERE r.answer=?""", (row['answer_id'],)).fetchone()
            if saved:
                if (saved['revision'] != revision or saved['user_message'] != row['user_id']
                        or saved['status'] != 'completed'):
                    return None
                break
        elif row['answer_mode'] != 'renli':
            return None
        question = row['question']
        if (not question or row['photo'] or row['shape'] or memory_events._CUT.search(question)
                or memory_events.refuses(question) or dao_context._refused_source(question)):
            return None
    else:
        return None
    # Neither hidden turns nor their original wording may bridge a gap.
    ids = {turn[key] for turn in recent[:gap + 1] for key in ('answer_id', 'user_id')}
    shown = {r['id']: r for r in visible if r['id'] in ids}
    if len(shown) != 2 * (gap + 1):
        return None
    scope = json.loads(saved['scope_json'])
    # Ordinary chat alone retains its three-turn limit. Every unbound
    # Tianji reply needs an explicit link to the saved reading.
    linked = False
    for turn in recent[:gap]:
        text = shown[turn['user_id']]['content']
        if advisory_routing.reading_bridge(text, scope['focus']):
            linked = True
        elif turn['answer_mode'] == 'tianji':
            return None
    if gap > 3 and not linked:
        return None
    at = advisory.instant(saved['started_at']).astimezone(zone)
    now = advisory.instant(started_at).astimezone(zone)
    # A civil midnight, the 23:00 pillar change, or travel makes the old result
    # unsuitable as current evidence. Keep its topic so the caller can recompute.
    fresh = (saved['timezone'] == zone.key and at.date() == now.date()
             and (at.hour == 23) == (now.hour == 23)
             and ('hour' not in scope['focus'] or (at.hour + 1)//2 == (now.hour + 1)//2))
    if not fresh:
        scope.pop('verified', None)
        scope.pop('period_target', None)
    # Recall projects user text and appends detail to the reply. Take only the
    # visible short text, never reload private prose or substitute a retry time.
    ask, reply = shown[row['user_id']], shown[row['answer_id']]
    short = reply['content'][:saved['short_length']]
    return dict(scope, gap=gap, at=ask['created_at'], question=streaming.without_media(ask['content']),
                summary=streaming.plain_text(streaming.without_media(short)) if fresh else '')


def save_turn(con, token, acct, thread, body, stream=None, request_ip=None):
    started = time.monotonic()
    started_at = db.stamp()
    body = body.copy()
    spirit = None
    if 'spirit_index' in body:
        index = body.pop('spirit_index')
        if type(index) is not int or not 0 <= index < len(SPIRITS):
            raise Fault(400, 'invalid_spirit_index', '精灵编号无效，请重新打开对话。')
        spirit = SPIRITS[index]
    images = chat_images.read(body)
    image_digests = [hashlib.sha256(image).hexdigest() for image in images]
    if images and isinstance(body.get('content', ''), str) and not body.get('content', '').strip():
        question = chat_images.DEFAULT_QUESTION if len(images) == 1 else chat_images.MULTI_DEFAULT_QUESTION
    else:
        question = required(body, 'content', 6000).strip()
    current_only = memory_events.current_turn_only(question)
    client=required(body,'client_id',80)
    if not re.fullmatch(CLIENT_ID,client):raise Fault(400,'invalid_client_id','发送标识无效。')
    background = stream is not None and body.get('continue_in_background') is True
    turn_key = (acct, thread)
    lock=LOCKS[int(hashlib.sha256(thread.encode()).hexdigest(),16)%len(LOCKS)]
    if not lock.acquire(timeout=2):raise conversation_busy()
    attempt = None
    with usage_meter.capture_usage() as meter:
        try:
            with con:
                con.execute('BEGIN IMMEDIATE');db.own_thread(con,acct,thread); account=db.authenticate(con,token)
                archive_version=db.archive_version(con,acct)
                if account['id'] != acct: raise Fault(404,'not_found','会话不存在。')
                prior=db.turn_messages(con,thread,client)
                reference=image_chart.reference(body)
                requested_shape=None if current_only else body.get('shape_context')
                if isinstance(requested_shape,dict):
                    allowed = ripple_chat.FIELDS if ripple_chat.is_card(requested_shape) else shape_context.FIELDS
                    if set(requested_shape)-allowed: shape_context.invalid()
                    requested_shape={k:v for k,v in requested_shape.items() if v is not None}
                if prior and (prior[0]['content'] != question or db.image_digests(con, prior[0]['id']) != image_digests
                              or db.as_message(prior[0]).get('image_reference') != reference
                              or db.as_message(prior[0]).get('shape_context') != requested_shape):
                    raise Fault(409,'id_conflict','请为新内容使用新的发送标识。')
                if len(prior)==2:return {'user_message':db.as_message(prior[0]),'message':db.as_message(prior[1])}
                if background:
                    stream.continue_in_background = True
                    with BACKGROUND_LOCK:
                        BACKGROUND_TURNS[turn_key] = (client, stream)
                if 'profile_revision' in body and body['profile_revision'] != profile_revision(account['profile']):
                    raise Fault(409,'profile_changed','生辰资料刚刚更新，请刷新后重试。')
                profile=json.loads(account['profile']) if not current_only and account['profile'] else None
                revision=None if current_only else profile_revision(account['profile'])
                missing=() if current_only else advisory.missing_birth_fields(profile)
                if missing and requested_shape is not None:
                    raise Fault(422,'incomplete_profile',advisory.birth_notice(missing))
                if missing and profile:
                    profile.pop('pillars',None)
                    if profile.get('date_known') is False:
                        for key in ('calendar','year','month','day','leap_month'):profile.pop(key,None)
                shape, captured = turn_router.validate_attachment(requested_shape, profile, revision)
                recent = [] if current_only else db.recent_answers(con, thread)
                previous_mode = recent[0]['answer_mode'] if recent else None
                if current_only:
                    route = turn_router.Route('image' if images else 'chat', ordinary=True)
                else:
                    route = turn_router.select(con, thread, question, profile, revision, missing, body, shape, captured,
                                               recent=recent)
                now=db.stamp();uid=prior[0]['id'] if prior else str(uuid.uuid4())
                if not prior:
                    con.execute("INSERT INTO messages VALUES (?,?,?,'user',?,'[]',?)",(uid,thread,client,question,now))
                    con.execute("UPDATE conversations SET updated_at=?, title=CASE WHEN title='新对话' THEN ? ELSE title END WHERE id=? AND account=?",(now,question[:25],thread,acct))
                    if images:
                        db.save_images(con, uid, image_digests, images)
                    if reference:
                        con.execute('INSERT INTO image_references(user_message,reference_json) VALUES(?,?)',
                                    (uid,json.dumps(reference)))
                if not prior and not current_only and 'shape_context' in body:
                    con.execute('INSERT INTO shape_turns(user_message,shape_json) VALUES(?,?)',
                                (uid,json.dumps(shape,ensure_ascii=False)))
                chart = admin_chat.chart_snapshot(profile, {} if current_only or missing else body)
                if (not current_only and not missing and route.kind == 'chat' and dao_context.uses_account_pair(question)
                        and (not route.ordinary or dao_context.pasted_natal_request(question))):
                    chart['pair_revision'] = revision
                attempt=admin_chat.begin_attempt(con,uid,token,request_ip,started_at,chart)
            def same_pair_profile(source):
                # Bind the original request to its completed attempt in this conversation.
                # Neither its snapshot nor the revision belongs in the model's history.
                row = con.execute("""SELECT a.chart_json FROM messages u LEFT JOIN chat_attempts a
                    ON a.user_message=u.id AND a.status='completed'
                    WHERE u.conversation=? AND u.role='user' AND u.id<>? AND u.content=?
                    ORDER BY u.rowid DESC,a.id DESC LIMIT 1""", (thread,uid,source)).fetchone()
                return bool(row and row[0] and json.loads(row[0]).get('pair_revision') == revision)
            def check_snapshot():
                fresh=db.authenticate(con,token)
                db.own_thread(con,acct,thread)
                if db.archive_version(con,acct)!=archive_version:
                    raise Fault(409,'memory_changed','会话记忆刚刚更新，请重新发送。')
                if not current_only and fresh['profile']!=account['profile']:raise Fault(409,'profile_changed','资料刚刚更新，请重新发送。')
            # A pending chat/vision intent can still redirect, including a layout
            # question covered by an earlier translation instruction.
            answer_mode = 'tianji' if route.local or route.kind in ('city', 'ripple') else None
            def on_mode(mode):
                nonlocal answer_mode
                answer_mode = mode
            recall = None if current_only else memory_events.Recall(con, acct, thread, question, advisory.instant(started_at),
                                          advisory.observation_zone(body.get('observation_context')),
                                          translating=bool(route.translation))
            def companion(today):
                state = impressions.context(con, acct, question)
                return impression_insight.for_reply(recall.preferences(con, acct, state), today)
            # Use the untrimmed local turns before relevance filtering. A
            # missing handover in the writer's context cannot change the speaker.
            guest = not current_only and route.kind == 'chat' and advisory_routing.different_speaker(
                question, db.speaker_history(con, thread, recent))
            reading_state = {'guest': guest}
            eligible = (not current_only and route.kind == 'chat' and not guest and not missing and not route.translation and not route.ordinary
                        and not (images or route.image_chart or recall.veto)
                        and not (dao_context._PAIR.search(question) or dao_context._GROUP.search(question))
                        and not advisory_days.OTHER_PERSON.search(question)
                        and not advisory_days.accessory_for_other(question)
                        and not dao_context.pair_excludes_account(question, [
                            dict(role='user', content=r['question']) for r in reversed(recent) if r['question']]))

            def bind_prior(rows):
                previous = _prior_reading(con, recent, rows, revision, zone, started_at)
                if previous:
                    reading_state['prior'] = previous

            def lookup(terms):
                if current_only:
                    return {'current_thread': []}
                # Expanded retrieval terms cannot restore a reading withheld on the original question.
                bind = eligible and not recall.reset and terms == question
                context = db.memory(con, acct, thread, terms, uid, recall=recall,
                                    on_visible=bind_prior if bind else None)
                if terms == question and route.kind == 'chat' and recall.meal_topic():
                    reading_state['meal_topic'] = True
                return context

            options={'username':None if current_only else account['username'], 'lookup': lookup,
                     'companion': None if current_only else companion,
                     'on_mode': on_mode, 'previous_mode': previous_mode,
                     'observation_context': body.get('observation_context'), 'missing_birth': missing}
            if current_only:
                options['reading_state'] = {'current_only': True}
            elif route.kind == 'chat':
                options['same_pair_profile'] = same_pair_profile
                options['reading_state'] = reading_state
                # Only the chat writer needs these, after generate() looks up the archive.
                options['dietary_preferences'] = recall.meal_preferences
            if not current_only and not missing and 'daily_fortune' in body and body.get('profile_revision') == revision:
                options['daily_fortune'] = current_daily_fortune(
                    body['daily_fortune'], body.get('observation_context'), advisory.instant(started_at))
            zone = (advisory.observation_zone(options['observation_context'])
                    or advisory.observation_zone(options.get('daily_fortune')) or ZoneInfo('Asia/Shanghai'))
            if stream is not None:
                stream.start(client)
                sent_mode = False
                def emit_delta(chunk):
                    nonlocal sent_mode
                    data = {'text': chunk}
                    if not sent_mode and chunk.strip():
                        streaming.visible_text()
                        data['answer_mode'] = answer_mode or 'tianji'
                        sent_mode = True
                    stream.event('delta', data)
                def publish(chunk):
                    check_snapshot()
                    emit_delta(chunk)
                def progress(phase, sources=None):
                    check_snapshot()
                    data = {'phase': phase}
                    if answer_mode == 'tianji':
                        data['answer_mode'] = answer_mode
                    if sources:
                        data['sources'] = sources
                    stream.event('progress', data)
                options['on_delta']=publish
                options['on_progress']=progress
                progress('understanding')
            detail = None
            writer = {}

            def build_view():
                if route.translation or route.ordinary or writer.get('task'):
                    return None
                mode = answer_mode or 'tianji'
                if ((images or route.image_chart) and
                        (mode != 'tianji' or not route.image_chart or not route.image_chart.get('selected'))):
                    return None
                own = (mode == 'tianji' and route.kind == 'chat' and not route.image_chart
                       and not missing and writer.get('personal'))
                return dialogue_view.build(question, text, detail, mode, chart=route.image_chart,
                                           profile=profile if own else None, kind=route.kind)

            if not route.local:
                with streaming.request_scope(stream) as writer:
                    if spirit is not None:
                        writer['spirit'] = spirit
                    generation_body = ({k: body[k] for k in ('image_jpeg', 'image_jpegs') if k in body}
                                       if current_only else body)
                    route, text, citations, detail = turn_router.generate(route, question, profile, generation_body, options)
                view = build_view()
            if stream is not None:
                stream.check_connection()
            with con:
                con.execute('BEGIN IMMEDIATE')
                check_snapshot()
                if route.local:
                    quota_allowed = True
                    if route.kind == 'mechanism':
                        con.execute('INSERT INTO shape_turns(user_message,mechanism_topic) VALUES(?,?) '
                                    'ON CONFLICT(user_message) DO UPDATE SET mechanism_topic=excluded.mechanism_topic',
                                    (uid, route.topic))
                        quota_allowed = db.count_shape_answer(con, acct)
                    text = turn_router.local_answer(route, question, profile, missing, quota_allowed=quota_allowed)
                    text, detail = turn_router.local_display(text)
                    citations = []
                    view = build_view()
                now=db.stamp();aid=str(uuid.uuid4());con.execute("INSERT INTO messages VALUES (?,?,?,'assistant',?,?,?)",(aid,thread,client,text,json.dumps(citations,ensure_ascii=False),now))
                # Local readings can finish without calling the chat writer.
                con.execute('INSERT INTO answer_modes(answer,answer_mode) VALUES(?,?)', (aid, answer_mode or 'tianji'))
                if answer_mode == 'renli' and recall is not None:
                    recall.completed(con, text)
                ripple_chat.remember(con,aid,revision,route.reading)
                db.save_detail(con, aid, detail, kind='feng_shui' if route.kind == 'feng_shui' else 'professional')
                if route.image_chart:
                    image_chart.save(con, aid, uid, route.image_chart)
                db.save_view(con, aid, view)
                con.execute('UPDATE conversations SET updated_at=? WHERE id=? AND account=?',(now,thread,acct))
                admin_chat.finish_attempt(con, attempt, 'completed', time.monotonic()-started, meter.summary())
                if (eligible and route.kind == 'chat' and answer_mode == 'tianji' and not route.image_chart
                        and not writer.get('task') and writer.get('personal') is not False
                        and (scope := _reading_scope(reading_state.get('current')))):
                    con.execute('INSERT INTO personal_readings(answer,attempt,revision,timezone,scope_json) VALUES(?,?,?,?,?)',
                                (aid, attempt, revision, zone.key, json.dumps(scope)))
                both=db.turn_messages(con,thread,client)
                if background:
                    # Stop and commit claim the same entry. If stop won, roll back the
                    # whole reply, including any quota and detail, before releasing the lock.
                    with BACKGROUND_LOCK:
                        if BACKGROUND_TURNS.pop(turn_key, None) is None:
                            raise PeerClosed()
            # A deterministic answer can bypass both the model stream and
            # the detail renderer. Give every new answer one first-text event.
            if stream is not None and not sent_mode and text.strip():
                # The quota and answer are now durable; a retry replays this exact result.
                attempt=None
                emit_delta(text)
            return {'user_message':db.as_message(both[0]),'message':db.as_message(both[1])}
        except Exception as exc:
            if attempt is not None:
                disconnected = isinstance(exc, (PeerClosed, BrokenPipeError, ConnectionResetError))
                status = 'disconnected' if disconnected else 'failed'
                code = exc.code if isinstance(exc, Fault) else ('peer_closed' if disconnected else 'internal_error')
                if background and stream.cancelled:
                    status, code = 'disconnected', 'cancelled'
                with con:
                    admin_chat.finish_attempt(con, attempt, status, time.monotonic()-started, meter.summary(), code)
            raise
        finally:
            if background:
                with BACKGROUND_LOCK:
                    BACKGROUND_TURNS.pop(turn_key, None)
            lock.release()


class PeerClosed(Exception):
    pass


class TurnStream:
    """One HTTP response. A slow receiver cannot queue tokens or hold the model indefinitely."""
    def __init__(self, handler):
        self.handler = handler
        self.started = False
        self.closed = threading.Event()
        self.continue_in_background = False
        self.cancelled = False
        self.write_lock = threading.Lock()
        self.upstream_lock = threading.Lock()
        self.upstream = None

    def start(self, client_id):
        if self.started:
            return
        h = self.handler
        h.connection.settimeout(5)
        h.close_connection = True
        h.send_response(200)
        h.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        h.send_header('Cache-Control', 'no-store, no-transform')
        h.send_header('X-Accel-Buffering', 'no')
        h.send_header('X-Content-Type-Options', 'nosniff')
        h.send_header('Connection', 'close')
        self.started = True
        try:
            h.end_headers()
        except OSError:
            self._disconnect()
            return
        self.event('start', {'client_id': client_id})
        threading.Thread(target=self._keepalive, daemon=True).start()

    def check_connection(self):
        if self.cancelled:
            raise PeerClosed()
        if self.closed.is_set():
            return False
        sock = self.handler.connection
        try:
            if not (select.select([sock], [], [], 0)[0] and not sock.recv(1, socket.MSG_PEEK)):
                return True
        except (OSError, ValueError):
            pass
        self._disconnect()
        return False

    def watch_upstream(self, sock):
        # A duplicate descriptor can interrupt reads even after urllib hands its socket
        # to HTTPResponse. It is released at the end of this turn or when the next call starts.
        with self.upstream_lock:
            if self.cancelled:
                raise PeerClosed()
            if self.upstream is not None:self.upstream.close()
            self.upstream = socket.socket(fileno=os.dup(sock.fileno()))

    def release_upstream(self):
        with self.upstream_lock:
            if self.upstream is not None:
                self.upstream.close()
                self.upstream = None

    def _disconnect(self):
        if self.continue_in_background:
            self.closed.set()
            return
        self.cancel()
        raise PeerClosed()

    def cancel(self):
        with self.upstream_lock:
            self.cancelled = True
            self.closed.set()
            if self.upstream is not None:
                with contextlib.suppress(OSError):
                    self.upstream.shutdown(socket.SHUT_RDWR)

    def _write(self, data):
        with self.write_lock:
            if not self.check_connection():
                return
            try:
                self.handler.wfile.write(data)
                self.handler.wfile.flush()
            except OSError:
                self._disconnect()

    def event(self, event, payload):
        text = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
        self._write(f'event: {event}\ndata: {text}\n\n'.encode())

    def _keepalive(self):
        next_ping = time.monotonic() + 10
        while not self.closed.wait(0.5):
            try:
                self.check_connection()
                if time.monotonic() >= next_ping:
                    self._write(b': keep-alive\n\n')
                    next_ping = time.monotonic() + 10
            except PeerClosed:
                return


def accepts_stream(header):
    for media in (header or '').lower().split(','):
        value, *params = (part.strip() for part in media.split(';'))
        if value == 'text/event-stream':
            quality=next((p[2:] for p in params if p.startswith('q=')), '1')
            try:
                if 0 < float(quality) <= 1:return True
            except ValueError:pass
    return False


@dataclass
class ReportPage:
    html: str = ''
    status: int = 200
    location: str | None = None
    cookie: str | None = None


def report_cookie(value, max_age):
    return f'{REPORT_COOKIE}={value}; Path={ADMIN_PATH}/; Max-Age={max_age}; HttpOnly; Secure; SameSite=Strict'


class Handler(BaseHTTPRequestHandler):
    server_version='Guigui'; sys_version=''; protocol_version='HTTP/1.0'
    def log_message(self,*args):pass

    def send_json(self,status,data):
        raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(raw)

    def send_admin_page(self, page):
        browser = isinstance(page, ReportPage)
        raw = (page.html if browser else page).encode('utf-8')
        self.send_response(page.status if browser else 200)
        if browser and page.location:
            self.send_header('Location', page.location)
        if browser and page.cookie:
            self.send_header('Set-Cookie', page.cookie)
        for key,value in {
            'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(raw)),
            'Cache-Control':'no-store','Referrer-Policy':'same-origin' if browser else 'no-referrer',
            'X-Content-Type-Options':'nosniff',
            'X-Frame-Options':'DENY',
            'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        }.items():
            self.send_header(key,value)
        self.end_headers()
        self.wfile.write(raw)

    def cookie_token(self, name):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
        except CookieError:
            return None
        cookie = cookies.get(name)
        if cookie and re.fullmatch(r'[A-Za-z0-9_-]{43}', cookie.value):
            return cookie.value
        return None

    def report_form(self):
        if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            raise Fault(415, 'invalid_content_type', '请使用网页登录表单。')
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 8192:
                raise ValueError
            fields = parse_qs(self.rfile.read(size).decode(), keep_blank_values=True,
                              strict_parsing=True, max_num_fields=4, errors='strict')
            if any(len(values) != 1 for values in fields.values()):
                raise ValueError
        except (UnicodeError, ValueError):
            raise Fault(400, 'invalid_form', '请重新填写登录表单。') from None
        return {name: values[0] for name, values in fields.items()}

    def report_access(self, con, path, query):
        login = path == '/admin/login'
        if self.command == 'GET' and login:
            return ReportPage(admin_view.login_page(logins=query == 'report=logins'))
        if self.command != 'POST':
            raise Fault(405, 'method_not_allowed', '请使用网页表单。')
        # The TLS proxy forwards Host. Never accept a form submitted by another site.
        origin = self.headers.get('Origin')
        host = self.headers.get('Host')
        if not host or origin != 'https://' + host:
            raise Fault(403, 'origin_denied', '请从对话后台网页重新提交。')
        if not login:
            token = self.cookie_token(REPORT_COOKIE)
            if token:
                with con:
                    con.execute('DELETE FROM sessions WHERE digest=?', (db.session_digest(token, scope='report'),))
            return ReportPage(status=303, location=ADMIN_PATH+'/login', cookie=report_cookie('', 0))
        form = self.report_form()
        logins = form.get('report') == 'logins'
        ip = admin_chat.source_ip(self.client_address[0], self.headers)
        try:
            rate(('identity', ip))
            with auth_capacity():
                session = identity.login(con, form, ip, scope='report')
        except Fault as error:
            return ReportPage(admin_view.login_page(error.message, logins=logins), status=error.status)
        return ReportPage(status=303, location=ADMIN_PATH+('/chat/logins' if logins else '/chat'),
                          cookie=report_cookie(session['token'], db.REPORT_TTL))

    def admin_read(self, con, path, query):
        if path in ('/admin/models', '/admin/models/reveal'):
            token = session_token(self.headers)
            actor = identity.require_admin(con, token)
            if query:
                raise Fault(400, 'invalid_query', '请通过管理页面查看。')
            if path == '/admin/models' and self.command == 'GET':
                return model_pool.snapshot()
            if path != '/admin/models/reveal' or self.command != 'POST':
                raise Fault(405, 'invalid_method', '请求方式错误。')
            body = self.body(2048)
            # Authenticate the owner again before reading a single credential.
            rate(('model_key', actor), limit=6)
            with auth_capacity():
                person = db.authenticate(con, token)
                verified = db.matches(identity.supplied(body, 'password'), person['password_digest'])
            with con:
                con.execute('BEGIN IMMEDIATE')
                identity.require_admin(con, token)
                if verified:
                    result = model_pool.reveal(body.get('id'))
                identity.audit(con, actor, None, 'reveal_model_key' if verified else 'denied_model_key')
            if not verified:
                raise Fault(403, 'wrong_password', '管理员密码不正确。')
            return result
        if path in ('/admin/login', '/admin/logout'):
            return self.report_access(con, path, query)
        photo = re.fullmatch(r'/admin/chat/images/(' + ID + r')', path)
        if photo:
            with con:
                con.execute('BEGIN IMMEDIATE')
                if 'Authorization' in self.headers:
                    actor = identity.require_admin(con, session_token(self.headers))
                else:
                    token = self.cookie_token(REPORT_COOKIE)
                    if not token:
                        raise Fault(401, 'session_required', '请先登录。')
                    actor = identity.require_admin(con, token, scope='report')
                if self.command != 'GET':
                    raise Fault(405, 'read_only', '该管理接口仅支持 GET。')
                image = chat_images.lookup(con, photo[1], account=None)
                identity.audit(con, actor, image['account'], 'read_chat_image')
            return lab_api.Response(image['jpeg'], 'image/jpeg', headers={
                'Cross-Origin-Resource-Policy': 'same-origin',
                'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'"})
        routes={'/admin/chat':('turns',admin_view.render),'/admin/chat/logins':('logins',admin_view.render_logins),
                '/admin/turns':('turns',None),'/admin/logins':('logins',None)}
        if path not in routes:
            raise Fault(404,'not_found','未找到接口。')
        kind,render=routes[path]
        browser = False
        if render and self.command == 'GET' and 'Authorization' not in self.headers:
            token = self.cookie_token(REPORT_COOKIE)
            accepts_html = any(part.split(';', 1)[0].strip().lower() == 'text/html'
                               for part in self.headers.get('Accept', '').split(','))
            browser = bool(token or accepts_html)
        if not browser:
            token = session_token(self.headers)
        with con:
            con.execute('BEGIN IMMEDIATE')
            if browser:
                login = ADMIN_PATH + '/login' + ('?report=logins' if kind == 'logins' else '')
                if not token:
                    return ReportPage(status=303, location=login)
                try:
                    actor = identity.require_admin(con, token, scope='report')
                except Fault as fault:
                    if fault.status not in (401,403):
                        raise
                    return ReportPage(status=303, location=login, cookie=report_cookie('', 0))
            else:
                actor=identity.require_admin(con,token)
            if self.command != 'GET':
                raise Fault(405,'read_only','该管理接口仅支持 GET。')
            if path == '/admin/chat':
                page, filters = admin_chat.read_report(con, query)
            else:
                page, filters = admin_chat.read_page(con, kind, query)
            identity.audit(con,actor,None,'read_'+kind)
        if browser:
            return ReportPage(render(page, filters, browser_session=True))
        return render(page,filters) if render else page

    def body(self, limit=65536):
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:raise Fault(400,'invalid_body','无效请求。')
        if length<0 or length>limit:raise Fault(413,'request_too_large','请求内容过长。')
        if not length:return {}
        if self.headers.get_content_type()!='application/json':raise Fault(415,'invalid_content_type','需要 JSON。')
        try:
            b = json.loads(self.rfile.read(length))
            if not isinstance(b,dict):
                raise ValueError
            if length > 65536 and 'image_jpeg' not in b and 'image_jpegs' not in b:
                raise Fault(413,'request_too_large','请求内容过长。')
            return b
        except (ValueError,AssertionError):raise Fault(400,'invalid_body','无效 JSON。')

    def dispatch(self,con):
        parts=urlsplit(self.path); path=parts.path; verb=self.command
        if path == '/guiguillm' or path.startswith('/guiguillm/'):
            return lab_api.route(self, con, parts, rate=rate, auth_capacity=auth_capacity, model_capacity=lab_capacity)
        if not path.startswith(PREFIX+'/'):raise Fault(404,'not_found','未找到接口。')
        path=path[len(PREFIX):]
        if path.startswith('/admin/'):
            return self.admin_read(con,path,parts.query)
        is_message = verb == 'POST' and re.fullmatch(r'/conversations/' + ID + '/messages', path)
        body=self.body(chat_images.MAX_REQUEST if is_message else 65536) if verb in ('POST','PUT') else {}
        if (verb,path)==('GET','/health'):return {'status':'ready','version':'1','session_hours':db.TTL // 3600}
        if path in ('/admin-activation','/account/recover'):
            raise Fault(410,'feature_retired','此版本已更新，请通过新版本的登录或忘记密码入口继续。')
        auth_routes={'/login':identity.login,'/register':identity.register,
                     '/account/recovery-requests':identity.request_recovery}
        if verb=='POST' and path in auth_routes:
            ip=admin_chat.source_ip(self.client_address[0],self.headers)
            if path=='/account/recovery-requests':
                rate(('recovery',ip),limit=5)
            else:
                rate(('identity',ip))
            with auth_capacity():
                return auth_routes[path](con,body,ip)
        token=session_token(self.headers); user=db.authenticate_app(con,token);acct=user['id']
        if path == '/impressions' and verb in ('GET','POST'):
            return impressions.route(con, token, verb, parts.query, body)
        photo = re.fullmatch(r'/images/(' + ID + ')', path)
        if verb == 'GET' and photo:
            return lab_api.Response(chat_images.lookup(con, photo[1], account=acct)['jpeg'], 'image/jpeg')
        if (verb,path)==('GET','/me'):return {**identity.public(user),'expires_at':db.stamp(user['expires'])}
        if (verb,path)==('GET','/manage/recovery-requests'):
            return identity.recovery_inbox(con,token,parts.query)
        reset=re.fullmatch(r'/manage/users/('+ID+r')/password-reset',path)
        action=re.fullmatch(r'/manage/recovery-requests/('+ID+r')/(resolve|dismiss)',path)
        if verb=='POST' and (reset or action):
            rate(('reset',acct))
            with auth_capacity():
                if reset:return identity.reset_user(con,token,body,account=reset[1])
                return identity.reset_user(con,token,body,request=action[1],dismiss=action[2]=='dismiss')
        if path.startswith(('/manage/','/analytics/')):
            return user_insights.route(con,token,verb,path,parts.query,body,self.headers.get('X-Guigui-Build'))
        if (verb,path)==('POST','/account/delete'):
            rate(('account',acct))
            with auth_capacity():return identity.delete_account(con,token,user,body)
        if (verb,path)==('POST','/logout'):
            with con:con.execute('DELETE FROM sessions WHERE digest=?',(db.token_hash(token),))
            return {'ok':True}
        if (verb,path)==('POST','/password'):
            rate(('account',acct))
            with auth_capacity():return identity.change_password(con,token,user,body)
        if (verb,path)==('PUT','/guide'):
            if set(body)!={'guide_completed'} or body['guide_completed'] is not True:
                raise Fault(422,'invalid_guide','请确认是否已完成指引。')
            with con:
                con.execute('UPDATE accounts SET guide_completed=1 WHERE id=?',(acct,))
            return {'guide_completed':True}
        if (verb,path)==('GET','/profile'):
            profile=json.loads(user['profile']) if user['profile'] else None
            if profile and advisory.missing_birth_fields(profile):
                profile.pop('pillars',None)
            return {'profile':profile, 'guide_completed':bool(user['guide_completed']),
                    'profile_revision':profile_revision(user['profile'])}
        if (verb,path)==('PUT','/profile'):
            profile=validate_profile(body.get('profile'))
            with con:
                con.execute('BEGIN IMMEDIATE');fresh=db.authenticate(con,token)
                previous=json.loads(fresh['profile']) if fresh['profile'] else None
                # New forms always submit date_known, and nil longitude means a deliberate clear.
                if (previous and 'date_known' not in profile and previous.get('birthplace')==profile['birthplace']
                        and previous.get('birth_timezone')==profile['birth_timezone']):
                    for key in ('birth_longitude','birth_country','birth_province','birth_city','birth_district','birth_address'):
                        if key not in body['profile'] and key in previous:profile[key]=previous[key]
                if (previous and previous.get('date_known') is False and 'date_known' not in profile
                        and all(previous.get(k)==profile[k] for k in ('year','month','day'))):
                    profile['date_known']=False
                if advisory.missing_birth_fields(profile):
                    profile.pop('pillars',None)
                stored=fresh['profile']
                if previous!=profile:
                    stored=json.dumps(profile,ensure_ascii=False)
                    con.execute('UPDATE accounts SET profile=? WHERE id=?',(stored,acct))
                    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='island_subscriptions'").fetchone():
                        con.execute('DELETE FROM island_subscriptions WHERE account=?',(acct,))
            return {'profile':profile,'profile_revision':profile_revision(stored),'guide_completed':bool(fresh['guide_completed'])}
        if (verb,path)==('GET','/conversations'):
            return {'conversations':[dict(r) for r in con.execute('SELECT id,title,created_at,updated_at FROM conversations WHERE account=? ORDER BY updated_at DESC,rowid DESC',(acct,))]}
        if (verb,path)==('POST','/conversations'):
            title=body.get('title') or '新对话'; cid=str(uuid.uuid4()); now=db.stamp()
            if not isinstance(title,str) or len(title)>160:raise Fault(400,'invalid_title','标题过长。')
            with con:
                con.execute('BEGIN IMMEDIATE');db.authenticate(con,token);con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',(cid,acct,title,now,now))
            return {'conversation':db.own_thread(con,acct,cid)}
        if (verb,path)==('POST','/island'):
            try:import island_updates
            except ModuleNotFoundError:raise Fault(503,'island_unavailable','灵动岛推送尚未配置。') from None
            return island_updates.register(con,acct,body,db.token_hash(token),user['expires'])
        if (verb,path)==('GET','/memory/search'):
            query=parse_qs(parts.query).get('q',[''])[0].strip()[:250]
            if not query:return {'messages':[]}
            rows = con.execute(f'SELECT m.*,d.detail,a.answer_mode,v.view_json,{db.IMAGE_COLUMNS} FROM messages m JOIN conversations c ON m.conversation=c.id '
                               'LEFT JOIN chat_images i ON i.user_message=m.id '
                               'LEFT JOIN answer_modes a ON a.answer=m.id '
                               'LEFT JOIN answer_views v ON v.answer=m.id '
                               'LEFT JOIN feng_shui_details d ON d.answer=m.id WHERE c.account=? AND '
                               '(instr(lower(m.content),lower(?))>0 OR instr(lower(d.detail),lower(?))>0) '
                               'ORDER BY m.rowid DESC',(acct,query,query))
            return {'messages':[db.as_message(r)|{'conversation_id':r['conversation']} for r in rows]}
        if (verb,path)==('POST','/analysis'):
            profile=json.loads(user['profile']) if user['profile'] else None
            advisory.require_birth(profile)
            with gated(): return advisory.analyze(profile,body.get('analysis_input'),body.get('hour_known'))
        deletion=re.fullmatch(r'/conversations/('+ID+r')',path)
        if verb=='DELETE' and deletion:
            with con:
                con.execute('BEGIN IMMEDIATE');db.authenticate(con,token)
                db.delete_conversation(con,acct,deletion[1])
            return {'ok':True}
        cancel = re.fullmatch(r'/conversations/('+ID+r')/messages/('+CLIENT_ID+r')/cancel',path)
        if verb == 'POST' and cancel:
            thread, client = cancel.groups()
            db.own_thread(con,acct,thread)
            if body:
                raise Fault(400,'invalid_body','停止回复无需附加内容。')
            key = (acct, thread)
            with BACKGROUND_LOCK:
                active = BACKGROUND_TURNS.get(key)
                cancelled = active is not None and active[0] == client
                if cancelled:
                    del BACKGROUND_TURNS[key]
                    active[1].cancel()
            return {'ok':True, 'cancelled':cancelled}
        match=re.fullmatch(r'/conversations/('+ID+r')/messages',path)
        if match:
            thread=match.group(1);db.own_thread(con,acct,thread)
            if verb=='GET':return {'messages':[db.as_message(r) for r in db.turn_messages(con,thread)]}
            if verb=='POST':
                # Reconnecting to an active turn needs no additional model slot.
                with BACKGROUND_LOCK:
                    if (acct, thread) in BACKGROUND_TURNS:
                        raise conversation_busy()
                ip=admin_chat.source_ip(self.client_address[0],self.headers)
                with gated():
                    if not accepts_stream(self.headers.get('Accept')):
                        return save_turn(con,token,acct,thread,body,request_ip=ip)
                    self.turn_stream=TurnStream(self)
                    result=save_turn(con,token,acct,thread,body,stream=self.turn_stream,request_ip=ip)
                self.turn_stream.start(body['client_id'])
                self.turn_stream.event('done',result)
                return None
        raise Fault(404,'not_found','未找到接口。')

    def handle_request(self):
        self.turn_stream=None
        try:
            with contextlib.closing(db.conn()) as con: result=self.dispatch(con)
            if isinstance(result,lab_api.Response):result.send(self)
            elif isinstance(result,(str,ReportPage)):self.send_admin_page(result)
            elif self.turn_stream is None:self.send_json(200,result)
        except Fault as ex:self.send_fault(ex)
        except (PeerClosed,BrokenPipeError,ConnectionResetError,TimeoutError):return
        except Exception as ex:
            print('request error: '+type(ex).__name__,file=sys.stderr,flush=True)
            self.send_fault(Fault(500,'internal_error','暂时无法完成请求。'))
        finally:
            if self.turn_stream is not None:self.turn_stream.closed.set()

    def send_fault(self, fault):
        body={'error':{'code':fault.code,'message':fault.message}}
        try:
            if self.turn_stream is not None and self.turn_stream.started:
                self.turn_stream.event('error',dict(body,status=fault.status))
            else:self.send_json(fault.status,body)
        except (PeerClosed,BrokenPipeError,ConnectionResetError,TimeoutError):pass
    do_GET=do_POST=do_PUT=do_DELETE=handle_request


@contextlib.contextmanager
def auth_capacity():
    if not AUTH_SLOTS.acquire(blocking=False):
        raise Fault(429,'busy','登录服务繁忙，请稍后再试。')
    try:yield
    finally:AUTH_SLOTS.release()


@contextlib.contextmanager
def gated():
    if not SLOTS.acquire(blocking=False):raise Fault(429,'busy','服务正在处理其他请求，请稍后重试。')
    try:yield
    finally:SLOTS.release()


@contextlib.contextmanager
def lab_capacity():
    if not LAB_SLOTS.acquire(blocking=False):
        raise Fault(429, 'busy', '测试请求较多，请稍后重试。')
    try:
        with gated():
            yield
    finally:
        LAB_SLOTS.release()


if __name__=='__main__':
    os.umask(0o077);db.initialize()
    with ThreadingHTTPServer(('127.0.0.1',int(os.environ.get('GUIGUI_PORT',8080))),Handler) as server:
        with contextlib.closing(db.conn()) as con:
            with con:
                admin_chat.recover_attempts(con)
                lab_store.recover_attempts(con)
            materials.recover_uploads(con)
        server.serve_forever()
