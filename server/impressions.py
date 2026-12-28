"""Account-owned daily questions and a user-controlled impression for the App."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs

import storage as db
import memory_events


def _invalid():
    raise db.Fault(400, 'invalid_input', '请核对输入内容。')


def local_day(offset):
    return (datetime.now(timezone.utc) + timedelta(minutes=offset)).date().isoformat()


def _stale():
    raise db.Fault(409, 'impression_changed', '内容已更新，请重新打开。')


def _value(body, field):
    text = body.get(field)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 160:
        _invalid()
    return text.strip()


def _history(con, account, offset, *, since=None):
    # A failed/cancelled turn has no assistant row. Never select the reply text,
    # a photo, or a generated placeholder in place of the user's own words.
    import chat_images
    return [dict(row) for row in con.execute("""
        SELECT u.id,u.conversation AS thread,r.id AS reply_id,u.content AS text,u.created_at AS source_at,
               coalesce(m.answer_mode,'tianji') AS mode,date(u.created_at,?) AS day
        FROM conversations c JOIN messages u ON u.conversation=c.id AND u.role='user'
        JOIN messages r ON r.conversation=u.conversation AND r.client_id=u.client_id AND r.role='assistant'
        LEFT JOIN answer_modes m ON m.answer=r.id
        WHERE c.account=? AND (? IS NULL OR julianday(u.created_at)>=julianday(?))
        AND (u.content NOT IN (?,?) OR NOT EXISTS (
            SELECT 1 FROM chat_images i WHERE i.user_message=u.id))
        ORDER BY u.created_at,u.rowid
    """, (f'{offset} minutes', account, since, since, chat_images.DEFAULT_QUESTION, chat_images.MULTI_DEFAULT_QUESTION))]


def _answers(con, account):
    return [dict(row) | {'choices':json.loads(row['choices'])} for row in con.execute("""
        SELECT question_id AS id,day,text,choices,answer FROM impression_questions
        WHERE account=? AND state='answered' ORDER BY day DESC,slot DESC
    """, (account,))]


def _note(con, account, offset=0):
    return con.execute("""SELECT n.user_message AS id,n.text,n.source,n.confirmed,n.welcomed,
                                 n.edited_at,m.created_at AS source_at,m.conversation AS thread,date(m.created_at,?) AS day
                          FROM impression_notes n JOIN messages m ON m.id=n.user_message
                          WHERE n.account=? AND n.text IS NOT NULL""", (f'{offset} minutes',account)).fetchone()


def _public(row):
    import impression_insight as insight

    # Legacy edits had no timestamp. Never date a correction by the old chat.
    edited = row['edited_at'] is not None or (row['confirmed'] and not insight.is_generated(row['text']))
    return dict(id=row['id'], text=row['text'], confirmed=bool(row['confirmed']),
                source=row['text'] if edited else row['source'],
                source_kind='user_edit' if edited else 'message',
                source_at=row['edited_at'] if edited else row['source_at'])


_VETO = (r'(?:(?:别|不要|不再|不用|不许|不准|不必|无需|我不想你|我不希望你)(?:再|继续)?'
         r'(?:[使套沿引]?用|参考|按|根据|结合|拿|提起?|记住?|把[这那][个条]?当成?)|不用)')
_PREFERENCE = r'(?:你对我|我|你|之前|以前|过去|原来|上次|记住|记下|保存|[这那][条个份]?|旧|的){0,6}(?:印象|偏好|记忆)'
_NO_PREFERENCES = re.compile(
    r'(?:^|[。！!；;\n，,])\s*(?:我希望|请|你|这次|这回|这轮|以后|今后|先|就)*'
    rf'(?:{_VETO}{_PREFERENCE}|{_PREFERENCE}(?:是错的|不对|有误)?[，, ]*(?:以后|这次|请|你)*{_VETO})')


def declines_preferences(question):
    if question and re.search(r'印象|偏好|记忆', question):
        # This turn can decline personalization without editing the account.
        import feng_shui
        import impression_questions as questions
        for part in re.split(r'[。！!；;\n]', questions._QUOTE.sub('', feng_shui.active_request(question))):
            veto = _NO_PREFERENCES.search(part)
            if veto and not (questions._OTHER.search(part[:veto.start()]) or feng_shui.TRANSLATION.search(part)
                             or re.search(r'代写|帮我写|改写|润色|台词|扮演|假设', part[:veto.start()])):
                return True
    return False


def context(con, account, question=''):
    """Read only explicit, still-current memories. Never infer or issue a question here."""
    if declines_preferences(question):
        return {'impression': None, 'answers': []}
    note = _note(con, account)
    return {'impression': _public(note) if note and note['confirmed'] else None,
            'answers': _answers(con, account)}


def _dismiss(con, account, note):
    import impression_insight as insight

    con.execute("""UPDATE impression_notes SET text=NULL,source=NULL,confirmed=0,edited_at=NULL
                   WHERE account=? AND user_message=?""", (account, note['id']))
    # Deleting a conversation also deletes its exclusions. Keep only the last
    # eligible ID per older thread so none can resurface when this one is gone.
    older = {}
    for row in _history(con, account, 0):
        if row['id'] == note['id']:
            break
        if row['thread'] != note['thread']:
            older.setdefault(row['thread'], []).append(row)
    for rows in older.values():
        previous = insight.candidate(rows, set())
        if previous:
            con.execute('INSERT OR IGNORE INTO impression_notes(account,user_message) VALUES(?,?)',
                        (account, previous['id']))


def _change(con, account, day, action, body):
    """Validate the owner's current state before writing. Return feedback for an answer."""
    import impression_questions as questions

    if action == 'stop':
        con.execute('UPDATE impression_days SET stopped=1 WHERE account=? AND day=?', (account, day))
        return None
    key = _value(body, 'id')
    feedback = None
    if action in ('answer', 'skip', 'forget'):
        row = con.execute("""SELECT day,state,answer FROM impression_questions
                             WHERE account=? AND question_id=?""", (account, key)).fetchone()
        if not row:
            _stale()
        state = row['state']
        if action == 'skip' and state == 'skipped' and row['day'] == day:
            return None
        if state == 'pending':
            if row['day'] != day or action == 'forget' or _stopped(con, account, day):
                _stale()
        elif state != 'answered' or action == 'skip':
            _stale()
        answer = None
        if action == 'answer':
            answer = _value(body, 'answer')
            feedback = questions.feedback(key, answer)
            if answer == row['answer']:
                return feedback
        target = {'answer':'answered', 'skip':'skipped', 'forget':'forgotten'}[action]
        when = datetime.now(timezone.utc).isoformat(timespec='seconds') if answer else None
        con.execute("""UPDATE impression_questions SET state=?,answer=?,answered_at=?
                       WHERE account=? AND question_id=?""", (target, answer, when, account, key))
        replaces_memory = state == 'answered'
    else:
        note = _note(con, account)
        if not note or note['id'] != key:
            _stale()
        text = _value(body, 'text') if action == 'edit' else note['text']
        if action == 'dismiss':
            _dismiss(con, account, note)
        elif action == 'edit' and text != note['text']:
            when = datetime.now(timezone.utc).isoformat(timespec='seconds')
            con.execute("""UPDATE impression_notes SET text=?,edited_at=?,confirmed=1
                           WHERE account=? AND user_message=?""", (text, when, account, key))
        else:
            con.execute("""UPDATE impression_notes SET confirmed=1
                           WHERE account=? AND user_message=?""", (account, key))
        replaces_memory = note['confirmed'] and (action == 'dismiss' or text != note['text'])
    if action in ('answer', 'edit') and questions.declines_followup(
            [dict(text=answer if action == 'answer' else text)]):
        con.execute("UPDATE impression_notes SET welcomed=1 WHERE account=? AND text IS NOT NULL", (account,))
    if replaces_memory:
        # The chat writer checks this revision before publishing and committing.
        con.execute("""INSERT INTO archive_versions VALUES(?,1)
                       ON CONFLICT(account) DO UPDATE SET revision=revision+1""", (account,))
    return feedback


def _stopped(con, account, day):
    return con.execute("SELECT 1 FROM impression_days WHERE account=? AND day=? AND stopped=1",
                       (account, day)).fetchone() is not None


def _question(con, account, day, history, answers, action, note):
    import impression_insight as insight
    import impression_questions as questions

    if _stopped(con, account, day):
        return None
    if note and note['confirmed'] and not insight.is_generated(note['text']):
        # An edit is the user's own statement outside any chat/translation thread.
        # Use it only for selection, never as an answer or permission to follow up.
        history = [*history, dict(text=note['text'], day=note['day'], thread=None, mode='renli')]
    today = con.execute("""SELECT question_id AS id,text,choices,state FROM impression_questions
                           WHERE account=? AND day=? ORDER BY slot""", (account, day)).fetchall()
    pending = today[-1] if today and today[-1]['state'] == 'pending' else None
    if pending:
        # A chat or a correction to a previous answer may have settled the pending question.
        key = pending['id']
        if action not in ('open', 'answer', 'edit') or key not in questions.known(history, answers):
            return dict(id=key, text=pending['text'], choices=json.loads(pending['choices']))
        con.execute("UPDATE impression_questions SET state='retired' WHERE account=? AND question_id=?", (account, key))
    if len(today) == 2 or action not in ('open', 'answer', 'skip', 'edit'):
        return None
    excluded = {r[0] for r in con.execute('SELECT question_id FROM impression_questions WHERE account=?', (account,))}
    question = questions.choose(history, answers, excluded)
    if not question:
        return None
    con.execute("""INSERT INTO impression_questions(account,day,slot,question_id,text,choices,state)
                   VALUES(?,?,?,?,?,?,'pending')""",
                (account, day, len(today)+1, question['id'], question['text'],
                 json.dumps(question['choices'], ensure_ascii=False)))
    return question


def may_ask(con, account, proposal):
    """The existing explicit opt-in allows the same quiet callbacks as no setting."""
    import impression_questions as questions
    preference = con.execute("""SELECT state,answer,answered_at FROM impression_questions
                                WHERE account=? AND question_id='followup'""", (account,)).fetchone()
    if preference and (preference['state'] != 'answered' or
                       preference['answer'] != questions.BANK['followup']['choices'][2]):
        return False
    return memory_events.available(con, account, proposal, since=preference and preference['answered_at'])


def _impression(con, account, history, note, page, action):
    import impression_insight as insight

    if action == 'preview' and not note:
        offer = memory_events.candidate(history, page['day'])
        if offer and may_ask(con, account, offer):
            # Existing clients acknowledge by impression.id. Only the neutral
            # greeting leaves the server; this is not a saved or invited card.
            page['impression'] = dict(id=offer['id'], text=offer['greeting'], source='', confirmed=False)
            page['greeting'] = offer['greeting']
            return
    if not note:
        if action not in ('preview', 'open'):
            return
        # Only consider the latest candidate. Filtering dismissals before selection
        # would uncover an older impression immediately after "不留".
        guess = insight.candidate(history, set())
        if not guess or con.execute('SELECT 1 FROM impression_notes WHERE account=? AND user_message=?',
                                    (account, guess['id'])).fetchone():
            return
        source = next(row for row in history if row['id'] == guess['id'])
        page['impression'] = guess | {'confirmed':False, 'source_kind':'message', 'source_at':source['source_at']}
        if action == 'preview':
            if source['mode'] == 'renli' and not con.execute(
                    'SELECT 1 FROM impression_days WHERE account=? LIMIT 1', (account,)).fetchone():
                page['invite_id'] = source['reply_id']
        else:
            con.execute('INSERT INTO impression_notes(account,user_message,text,source) VALUES(?,?,?,?)',
                        (account, guess['id'], guess['text'], guess['source']))
        note = source
    else:
        page['impression'] = _public(note)
    if action not in ('preview','open'):
        return
    source = page['impression']['source']
    if not note['day'] or not 1 <= (date.fromisoformat(page['day']) - date.fromisoformat(note['day'])).days <= memory_events.lifetime(source):
        return
    welcome = insight.welcome(page['impression'], page['answers'])
    if not welcome:
        return
    preference = con.execute("""SELECT answered_at FROM impression_questions
                                WHERE account=? AND question_id='followup'""", (account,)).fetchone()
    if not memory_events.available(con, account, page['impression'], since=preference[0]):
        return
    if welcome == 'ask':
        page['greeting'] = insight.greeting(page['impression'])
    else:
        page['resume_id'] = note['thread']


def route(con, token, verb, query, body):
    if verb == 'GET':
        values = parse_qs(query, keep_blank_values=True).get('offset', [])
        if len(values) != 1 or not re.fullmatch(r'-?[0-9]{1,3}', values[0]):
            _invalid()
        offset, action = int(values[0]), 'preview'
    else:
        offset, action = body.get('offset'), body.get('action')
        if action not in ('open','answer','skip','stop','forget','confirm','edit','dismiss','seen'):
            _invalid()
    if type(offset) is not int or not -720 <= offset <= 840:
        _invalid()
    with con:
        con.execute('BEGIN' if action == 'preview' else 'BEGIN IMMEDIATE')
        account = db.authenticate(con, token)['id']
        day = local_day(offset)
        page = {'day':day, 'ask':False}
        if action == 'seen':
            # Acknowledging a visible welcome must not open the daily questions.
            key = _value(body, 'id')
            if body.get('day') != day:
                _stale()
            if not con.execute(
                    """UPDATE impression_notes SET welcomed=1
                       WHERE account=? AND user_message=? AND text IS NOT NULL""", (account, key)).rowcount:
                # A silent preview has no saved impression. Validate its owner
                # and eligibility before accepting a receipt, including retries.
                if con.execute("""SELECT 1 FROM memory_mentions s JOIN messages m ON m.id=s.source
                                  JOIN conversations c ON c.id=m.conversation
                                  WHERE c.account=? AND s.source=?""", (account,key)).fetchone():
                    return page | {'answers':[]}
                preview = dict(day=day, answers=_answers(con, account))
                _impression(con, account, _history(con,account,offset), _note(con,account,offset), preview, 'preview')
                if not preview.get('greeting') or preview['impression']['id'] != key:
                    _stale()
            memory_events.mentioned(con, key)
            return page | {'answers':[]}
        first = False
        reviewing = False
        if action == 'open':
            first = con.execute('INSERT OR IGNORE INTO impression_days(account,day) VALUES(?,?)',
                                (account, day)).rowcount == 1
        elif action != 'preview':
            if body.get('day') != day:
                _stale()
            if action in ('edit', 'dismiss'):
                current = _note(con, account)
                reviewing = bool(current and current['confirmed'])
            if not reviewing and not con.execute(
                    'SELECT 1 FROM impression_days WHERE account=? AND day=?', (account, day)).fetchone():
                _stale()
            page['feedback'] = _change(con, account, day, action, body)
        note = _note(con, account, offset)
        # Once a note is frozen the home-screen preview needs no archive scan.
        needs_history = (not reviewing and action in ('open','answer','skip','edit')) or (action == 'preview' and not note)
        history = _history(con, account, offset) if needs_history else []
        page['answers'] = _answers(con, account)
        _impression(con, account, history, note, page, action)
        if action != 'preview':
            # Reviewing a confirmed impression never issues, retires or answers a daily question.
            page['question'] = _question(con, account, day, history, page['answers'],
                                         'preview' if reviewing else action, note)
            page['ask'] = first and page['question'] is not None
        return page
