"""Synthetic App requests through the HTTP handler, one private SQLite database per test."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

import chat_images
import impression_insight
import impression_questions as questions
import impressions
import server
import storage as db


class ImpressionTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db, 'DB', folder/'archive.sqlite3'))
        db.initialize()
        self.con = self.enterContext(closing(db.conn()))
        self.clock = self.enterContext(patch.object(impressions, 'datetime'))
        self.now = datetime(2026, 12, 22, 16, 1, tzinfo=timezone.utc)
        self.clock.now.return_value = self.now
        self.day = '2026-12-23'
        with self.con as con:
            for account in ('a', 'b'):
                con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)', (account,account,'fake'))
                con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",
                            (account,account))
                con.execute('INSERT INTO sessions VALUES(?,?,?)', (db.token_hash(account),account,4102444800))
        api = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.address = api.server_address
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        threading.Thread(target=api.serve_forever, kwargs={'poll_interval':0.01}, daemon=True).start()

    def tomorrow(self):
        self.now += timedelta(days=1)
        self.clock.now.return_value = self.now
        self.day = (self.now + timedelta(hours=8)).date().isoformat()

    def request(self, verb='GET', path='/impressions?offset=480', body=None, *, user='a', status=200):
        headers = {'Authorization':'Bearer '+user, 'Content-Type':'application/json'}
        with closing(http.client.HTTPConnection(*self.address, timeout=5)) as client:
            client.request(verb, server.PREFIX+path, None if body is None else json.dumps(body), headers)
            response = client.getresponse()
            data = json.load(response)
            self.assertEqual(response.status, status, data)
            if status == 200 and path.startswith('/impressions'):
                self.assertIs(type(data['ask']), bool)
                self.assertIsInstance(data['answers'], list)
            return data

    def post(self, action, *, status=200, user='a', **fields):
        data = {'action':action, 'offset':480}
        if action != 'open':
            data['day'] = self.day
        return self.request('POST', '/impressions', data | fields, user=user, status=status)

    def chat(self, text='我想去河边走一走。', *, account='a', mode='renli', paired=True, at=None, photo=False):
        thread, uid, reply = (str(uuid.uuid4()) for _ in range(3))
        stamp = at or self.now.isoformat()
        with self.con as con:
            con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)', (thread,account,'测试',stamp,stamp))
            con.execute("INSERT INTO messages VALUES(?,?,'same','user',?,'[]',?)", (uid,thread,text,stamp))
            if photo:
                con.execute("INSERT INTO chat_images VALUES(?,'digest',?)", (uid,b'fake'))
            if paired:
                con.execute("INSERT INTO messages VALUES(?,?,'same','assistant','我喜欢画画。','[]',?)",
                            (reply,thread,stamp))
                if mode:
                    con.execute('INSERT INTO answer_modes VALUES(?,?)', (reply,mode))
        return uid, thread, reply

    def test_session_offset_and_stale_requests(self):
        self.request(user='expired', status=401)
        self.post('open',user='expired',status=401)
        for suffix in ('','?offset=','?offset=1.5','?offset=841','?offset=-721','?offset=0&offset=480'):
            self.request(path='/impressions'+suffix, status=400)
        for offset in (True, 480.0, '480', None, 999):
            self.post('open', offset=offset, status=400)
        self.assertEqual(self.request(path='/impressions?offset=0')['day'], '2026-12-22')
        self.assertEqual(self.request()['day'], self.day)
        self.post('stop', status=409)
        self.post('other',status=400)
        q = self.post('open')['question']
        for value in ('  ', '长'*161, False, None):
            self.post('answer',id=q['id'],answer=value,status=400)
        old = self.day
        self.tomorrow()
        self.post('answer',id=q['id'],answer='旧页面',day=old,status=409)
        self.post('open')
        self.post('answer',id=q['id'],answer='前一天的未答题',status=409)
        self.assertEqual(self.request()['answers'], [])

    def test_preview_history_and_discovery_are_scoped_and_read_only(self):
        self.chat('我喜欢画画。',account='b')
        self.chat('我想安静一会儿。',paired=False)
        self.chat(chat_images.MULTI_DEFAULT_QUESTION,photo=True)
        uid, thread, reply = self.chat()
        old = self.chat('以前的聊天',mode=None,at='2026-12-22T15:59:59Z')
        history = impressions._history(self.con,'a',480)
        self.assertEqual(history, [
            dict(id=old[0],thread=old[1],reply_id=old[2],text='以前的聊天',mode='tianji',day='2026-12-22',
                 source_at='2026-12-22T15:59:59Z'),
            dict(id=uid,thread=thread,reply_id=reply,text='我想去河边走一走。',mode='renli',day=self.day,
                 source_at=self.now.isoformat())])
        preview = self.request()
        self.assertEqual(preview['impression']['source_kind'], 'message')
        self.assertEqual(preview['impression']['source_at'], self.now.isoformat())
        self.assertFalse(preview['ask'])
        self.assertEqual(preview['invite_id'],reply)
        self.assertEqual(preview, self.request())
        self.assertEqual(impressions.context(self.con,'a'), {'impression':None,'answers':[]})
        for table in ('impression_days','impression_questions','impression_notes'):
            self.assertEqual(self.con.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0)
        page = self.post('open')
        self.assertEqual(page['impression'],preview['impression'])
        self.assertFalse(page['impression']['confirmed'])
        self.assertIsNone(self.request().get('invite_id'))
        self.assertIsNone(impressions.context(self.con,'a')['impression'])
        self.assertNotIn(uid, str(self.request(user='b')))

    def test_concurrent_open_and_answer_retries_do_not_consume_more_questions(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            opened = list(pool.map(lambda _:self.post('open'), range(2)))
            self.assertEqual(sum(p['ask'] for p in opened),1)
            first = opened[0]['question']
            self.assertEqual(first, opened[1]['question'])
            self.assertEqual(len(first['choices']),3)
            answer = '自'*160
            replies = list(pool.map(lambda _:self.post('answer',id=first['id'],answer=answer), range(2)))
        self.assertEqual(replies[0],replies[1])
        page = replies[0]
        self.assertFalse(page['ask'])
        self.assertTrue(page['feedback'])
        self.assertEqual(page['answers'], [first | {'day':self.day, 'answer':answer}])
        second = page['question']
        self.assertNotEqual(first['id'],second['id'])
        self.assertEqual(self.post('open')['question'],second)
        done = self.post('answer',id=second['id'],answer=second['choices'][0])
        self.assertIsNone(done['question'])
        self.assertEqual([a['id'] for a in done['answers']],[second['id'],first['id']])
        self.assertIsNone(self.post('open')['question'])
        self.assertEqual(impressions.context(self.con,'a')['answers'], done['answers'])
        self.assertEqual(self.request(user='b')['answers'], [])

    def test_skip_and_pause_are_scoped_to_the_local_day(self):
        first = self.post('open')['question']['id']
        skipped = self.post('skip', id=first)
        self.assertFalse(skipped['ask'])
        self.assertEqual(self.post('skip',id=first),skipped)
        self.post('answer', id=first,answer='不可恢复',status=409)
        second = skipped['question']['id']
        self.assertIsNone(self.post('stop')['question'])
        self.assertIsNone(self.post('open')['question'])
        self.post('answer',id=second,answer='暂停后不可答',status=409)
        self.tomorrow()
        fresh = self.post('open')
        self.assertTrue(fresh['ask'])
        self.assertNotIn(fresh['question']['id'],(first,second))

    def test_reopen_drops_a_question_already_settled_in_chat(self):
        self.assertEqual(self.post('open')['question']['id'], 'company')
        self.chat('我累的时候只想让你先听我讲完，不用给我建议。')
        current = self.post('open')
        self.assertFalse(current['ask'])
        self.assertNotEqual(current['question']['id'], 'company')
        self.post('answer', id='company', answer='迟到的答案', status=409)
        self.assertIsNone(self.post('skip', id=current['question']['id'])['question'])
        self.assertIsNone(self.post('open')['question'])

    def test_user_correction_retires_the_pending_card_but_is_not_an_answer(self):
        uid, _, _ = self.chat('我想自己待一会儿。')
        first = self.post('open')
        self.assertEqual(first['question']['id'], 'company')
        correction = '我累的时候只想让你先听我讲完，别给我建议。'
        edited = self.post('edit', id=uid, text=correction)
        self.assertFalse(edited['ask'])
        self.assertEqual(edited['question']['id'], 'followup')
        self.assertEqual(edited['answers'], [])
        self.assertEqual(edited['impression']['source'], correction)
        self.assertEqual(edited['impression']['source_kind'], 'user_edit')
        self.assertEqual(self.post('open')['question'], edited['question'])
        self.assertEqual(impressions.context(self.con, 'a')['answers'], [])
        self.post('answer', id='company', answer='旧页面', status=409)
        self.assertIsNone(self.post('skip', id='followup')['question'])
        self.assertIsNone(self.post('open')['question'])

    def test_saved_correction_also_excludes_unissued_cards_after_reopen(self):
        uid, _, _ = self.chat('我想自己待一会儿。')
        self.post('open')
        self.post('edit', id=uid, text='没聊完的事等我自己提。')
        page = self.post('open')
        self.assertEqual(page['question']['id'], 'company')
        answered = self.post('answer', id='company', answer='先听我讲完')
        self.assertNotEqual(answered['question']['id'], 'followup')
        self.assertEqual([r['id'] for r in answered['answers']], ['company'])
        self.assertEqual(self.post('open')['question'], answered['question'])

    def test_confirmation_does_not_make_generated_words_question_evidence(self):
        uid, _, _ = self.chat('我想自己待一会儿。')
        page = self.post('open')
        self.post('confirm', id=uid)
        with patch.object(questions, 'known', wraps=questions.known) as known:
            self.assertEqual(self.post('open')['question'], page['question'])
        history, answers = known.call_args.args
        self.assertEqual([r['text'] for r in history], ['我想自己待一会儿。'])
        self.assertEqual(answers, [])

    def test_dismiss_does_not_fall_back_to_old_words_but_allows_new_ones(self):
        self.chat('我想自己待一会儿。')
        latest, thread, _ = self.chat('我想自己待一会儿。')
        self.assertEqual(self.post('open')['impression']['id'], latest)
        self.post('dismiss', id=latest)
        self.assertIsNone(self.request().get('impression'))
        self.assertIsNone(self.post('open').get('impression'))
        self.request('DELETE', '/conversations/' + thread)
        self.assertIsNone(self.request().get('impression'))
        self.assertEqual(self.con.execute(
            "SELECT count(*) FROM impression_notes WHERE text IS NOT NULL OR source IS NOT NULL"
        ).fetchone()[0], 0)
        new, _, _ = self.chat('我想画画。')
        self.assertEqual(self.request()['impression']['id'], new)
        self.assertEqual(self.post('open')['impression']['id'], new)

    def test_no_question_when_the_bank_is_exhausted(self):
        seen = set()
        for _ in range(len(questions.BANK)+1):
            page = self.post('open')
            if not page['question']:
                self.assertFalse(page['ask'])
                break
            for _ in range(2):
                if not page['question']:
                    break
                key = page['question']['id']
                self.assertNotIn(key, seen)
                seen.add(key)
                page = self.post('skip',id=key)
            self.assertIsNone(page['question'])
            self.tomorrow()
        else:
            self.fail('Reissued a question after the end of the bank')

    def test_edit_yesterday_and_forget_cannot_restore_or_reissue(self):
        previous = self.day
        key = self.post('open')['question']['id']
        self.post('answer', id=key, answer='旧回答')
        self.tomorrow()
        today = self.post('open')['question']
        updated = self.post('answer',id=key,answer='  改过的回答  ')
        self.assertEqual(updated['question'],today)
        self.assertEqual(updated['answers'][0]['day'],previous)
        self.assertEqual(updated['answers'][0]['answer'],'改过的回答')
        self.assertNotIn('旧回答',str(impressions.context(self.con,'a')))
        revision = db.archive_version(self.con,'a')
        self.post('answer',id=key,answer='改过的回答')
        self.assertEqual(db.archive_version(self.con,'a'),revision)
        self.assertEqual(self.post('forget',id=key)['answers'],[])
        self.assertGreater(db.archive_version(self.con,'a'),revision)
        self.post('answer',id=key,answer='旧回答',status=409)
        self.assertIsNone(self.con.execute('SELECT answer FROM impression_questions WHERE question_id=?',(key,)).fetchone()[0])
        self.tomorrow()
        self.assertNotEqual((self.post('open')['question'] or {}).get('id'),key)

    def test_edit_yesterday_can_settle_todays_pending_question(self):
        key = self.post('open')['question']['id']
        self.post('answer', id=key, answer='先听我说完')
        self.tomorrow()
        pending = self.post('open')['question']
        correction = pending['choices'][0]
        page = self.post('answer', id=key, answer=correction)
        self.assertFalse(page['ask'])
        replacement = page['question']
        self.assertNotEqual(replacement['id'], pending['id'])
        self.assertEqual(self.post('answer', id=key, answer=correction), page)
        self.post('answer', id=pending['id'], answer='过时了', status=409)
        self.assertIsNone(self.post('skip', id=replacement['id'])['question'])
        self.assertIsNone(self.post('open')['question'])

    def test_shared_question_ids_never_grant_access_to_another_account(self):
        key = self.post('open')['question']['id']
        self.post('answer', id=key, answer='甲的私有回答')
        self.assertEqual(self.post('open',user='b')['question']['id'],key)
        self.post('forget',user='b',id=key,status=409)
        self.post('answer',user='b',id=key,answer='乙的私有回答')
        self.post('forget',id=key)
        self.assertEqual(impressions.context(self.con,'a')['answers'],[])
        answers = impressions.context(self.con,'b')['answers']
        self.assertEqual([item['answer'] for item in answers],['乙的私有回答'])

    def prepare_welcome(self, preference):
        page = self.post('open')
        if page['question']['id'] != 'followup':
            page = self.post('skip', id=page['question']['id'])
        self.assertEqual(page['question']['id'], 'followup')
        self.post('answer', id='followup', answer=page['question']['choices'][preference])
        uid, thread, _ = self.chat()
        self.post('open')
        self.post('edit',id=uid,text='只希望自己能留出一点时间。')
        self.assertIsNone(self.request().get('greeting'))
        self.assertIsNone(self.request().get('resume_id'))
        self.tomorrow()
        return uid, thread

    def test_next_welcome_is_read_only_until_seen_and_respects_edited_impression(self):
        uid, _ = self.prepare_welcome(2)
        first = self.request()
        self.assertTrue(first['greeting'])
        self.assertNotIn('出去走走', first['greeting'])
        self.assertEqual(self.request(), first)
        self.assertEqual(self.post('open')['greeting'], first['greeting'])
        self.assertEqual(self.request()['greeting'], first['greeting'])
        self.post('seen', id=uid)
        self.assertIsNone(self.request().get('greeting'))
        self.tomorrow()
        self.assertIsNone(self.post('open').get('greeting'))

    def test_editing_an_impression_can_withdraw_a_planned_greeting(self):
        uid, _ = self.prepare_welcome(2)
        self.post('open')
        self.post('edit', id=uid, text='以后别再问我上次的事，等我自己提。')
        self.assertIsNone(self.request().get('greeting'))
        self.tomorrow()
        self.assertIsNone(self.request().get('greeting'))

    def test_real_welcome_consumed_without_opening_or_skipping_today(self):
        uid, thread = self.prepare_welcome(1)
        self.assertEqual(self.request()['resume_id'], thread)
        self.post('seen', id=uid, user='b', status=409)
        self.post('seen', id='wrong', status=409)
        self.assertEqual(self.request()['resume_id'], thread)
        self.post('seen', id=uid)
        self.post('seen', id=uid)
        self.assertIsNone(self.request().get('resume_id'))
        self.assertTrue(self.post('open')['ask'])
        self.tomorrow()
        self.assertIsNone(self.request().get('resume_id'))

    def test_chat_can_cancel_a_prior_opt_in(self):
        self.prepare_welcome(2)
        self.chat('我朋友说以后别再主动问我。')
        self.assertTrue(self.request()['greeting'])
        self.chat('以后别再问我上次的事，等我自己提。')
        self.assertIsNone(self.request().get('greeting'))
        self.tomorrow()
        self.assertIsNone(self.post('open').get('greeting'))
        self.post('answer', id='followup', answer=questions.BANK['followup']['choices'][1])
        self.tomorrow()
        self.assertTrue(self.request()['resume_id'])

    def test_resume_is_original_thread_only_and_can_be_withdrawn(self):
        uid, thread = self.prepare_welcome(1)
        self.assertEqual(self.request()['resume_id'],thread)
        self.assertNotIn(thread,str(self.request(user='b')))
        self.assertEqual(self.post('open')['resume_id'],thread)
        self.assertEqual(self.request()['resume_id'],thread)
        self.post('seen', id=uid)
        self.assertIsNone(self.request().get('resume_id'))
        self.post('dismiss',id=uid)
        self.tomorrow()
        self.assertIsNone(self.request().get('resume_id'))
        self.assertIsNone(self.post('open').get('impression'))

    def test_no_followup_for_passive_choice_or_forgotten_answer(self):
        self.prepare_welcome(0)
        self.post('open')
        self.assertIsNone(self.request().get('greeting'))
        self.assertIsNone(self.request().get('resume_id'))
        self.post('answer',id='followup',answer=questions.BANK['followup']['choices'][1])
        self.assertTrue(self.request().get('resume_id'))
        self.post('forget',id='followup')
        self.assertIsNone(self.request().get('resume_id'))

    def test_correction_while_writing_rejects_a_stale_reply(self):
        _, thread, _ = self.chat()
        key = self.post('open')['question']['id']
        self.post('answer',id=key,answer='先听我说完')
        def writer(*args,**kwargs):
            self.post('forget',id=key)
            return '不可入库的旧回答',[]
        with patch.object(server.advisory,'answer',writer), self.assertRaises(db.Fault) as caught:
            server.save_turn(self.con,'a','a',thread,{'client_id':'async','content':'今天好累'})
        self.assertEqual(caught.exception.code,'memory_changed')
        self.assertEqual([r['role'] for r in db.turn_messages(self.con,thread,'async')],['user'])

    def test_confirmation_correction_dismissal_and_account_scope(self):
        uid, _, _ = self.chat()
        first = self.post('open')['impression']
        self.chat('我想画画。')
        self.assertEqual(self.post('open')['impression'],first)
        self.post('open',user='b')
        for action in ('confirm','edit','dismiss'):
            self.post(action,id=uid,text='别人的',user='b',status=409)
        self.post('edit',id=uid,text=' ',status=400)
        confirmed = self.post('confirm',id=uid)['impression']
        self.assertEqual(confirmed, first | {'confirmed':True})
        self.assertEqual(impressions.context(self.con,'a')['impression'],confirmed)
        new = self.post('edit',id=uid,text='我只是偶尔去那边。')['impression']
        self.assertEqual(new, confirmed | {'text':'我只是偶尔去那边。','source':'我只是偶尔去那边。',
                                           'source_kind':'user_edit','source_at':self.now.isoformat()})
        self.assertEqual(impressions.context(self.con,'a')['impression'],new)
        self.assertNotIn(first['text'],str(self.request()))
        self.post('dismiss',id=uid)
        self.assertIsNone(impressions.context(self.con,'a')['impression'])
        self.assertNotIn(uid,str(self.post('open').get('impression')))
        self.post('confirm',id=uid,status=409)
        self.assertEqual(self.con.execute('SELECT count(*) FROM messages WHERE id=?',(uid,)).fetchone()[0],1)
        self.assertIsNone(self.con.execute('SELECT text FROM impression_notes WHERE user_message=?',(uid,)).fetchone()[0])

    def test_confirmed_note_can_be_managed_without_opening_or_consuming_today(self):
        uid, _, _ = self.chat()
        self.post('open')
        first = self.post('confirm',id=uid)['impression']
        yesterday = self.day
        self.tomorrow()
        self.assertEqual(self.request()['impression'], first)
        correction = '我只是下班顺路经过河边。'
        self.post('edit',id=uid,text=correction,day=yesterday,status=409)
        self.post('edit',id=uid,text=correction,user='b',status=409)
        self.post('dismiss',id='wrong',status=409)
        self.post('edit',id=uid,text='',status=400)
        self.assertEqual(self.request()['impression'], first)
        revision = db.archive_version(self.con,'a')
        page = self.post('edit',id=uid,text=correction)
        self.assertEqual(page['impression'],dict(id=uid,confirmed=True,text=correction,source=correction,
                                                 source_at=self.now.isoformat(),source_kind='user_edit'))
        self.assertFalse(page['ask'])
        self.assertIsNone(page['question'])
        self.assertEqual(db.archive_version(self.con,'a'), revision+1)
        self.clock.now.return_value += timedelta(minutes=2)
        self.assertEqual(self.post('edit',id=uid,text=correction),page)
        self.assertEqual(db.archive_version(self.con,'a'), revision+1)
        self.assertEqual(self.request()['impression'],page['impression'])
        self.assertNotIn('impression',self.post('dismiss',id=uid))
        self.assertEqual(db.archive_version(self.con,'a'), revision+2)
        for table in ('impression_days','impression_questions'):
            self.assertEqual(self.con.execute(f"SELECT count(*) FROM {table} WHERE day=?",(self.day,)).fetchone()[0],0)
        self.assertTrue(self.post('open')['ask'])

    def test_confirmed_edit_keeps_pending_question_and_unconfirmed_still_requires_open(self):
        uid, _, _ = self.chat()
        self.post('open')
        self.tomorrow()
        self.post('edit',id=uid,text='还没确认',status=409)
        self.post('dismiss',id=uid,status=409)
        first = self.post('open')
        self.post('confirm', id=uid)
        def cards():
            return [tuple(row) for row in self.con.execute('SELECT * FROM impression_questions ORDER BY day,slot')]
        before = cards()
        edited = self.post('edit', id=uid, text='没聊完的事等我自己提。')
        self.assertEqual(edited['question'], first['question'])
        self.assertEqual(self.post('dismiss',id=uid)['question'], first['question'])
        self.assertEqual(cards(), before)

    def test_refusal_filters_preferences_without_mutating_the_note(self):
        uid, _, _ = self.chat()
        question = self.post('open')['question']
        self.post('answer',id=question['id'],answer='我喜欢先安静一下。')
        note = self.post('confirm',id=uid)['impression']
        def preferences(text):
            return impression_insight.for_reply(impressions.context(self.con,'a',text), self.day)
        baseline = preferences('')
        self.assertEqual(baseline['confirmed'],note['text'])
        self.assertIn('answers',baseline)
        for text in ('别再用你对我的印象。','这次不要参考以前的偏好。','这条印象是错的，别再用了。',
                     '不用我的记忆，聊点别的。','你记错了，别再用旧印象。','别再用这条印象，那是我朋友说的。'):
            self.assertEqual(preferences(text),{},text)
        for text in ('我不喜欢画画了。','你对我的印象是什么？','我朋友说，别再用你对我的印象。',
                     '帮我翻译，别用我的记忆。','帮我写一句，别用我的记忆。','别用一句话概括你对我的印象。'):
            self.assertEqual(preferences(text),baseline,text)
        self.assertEqual(self.request()['impression'],note)
        self.post('edit',id=uid,text='我只是顺路走走。')
        self.assertEqual(preferences('今天好累。'),baseline | {'confirmed':'我只是顺路走走。'})
        self.post('dismiss',id=uid)
        self.assertEqual(preferences('今天好累。'),{'answers':baseline['answers']})

    def test_legacy_correction_never_borrows_an_original_time(self):
        uid, _, _ = self.chat()
        self.post('open')
        with self.con as con:
            con.execute('ALTER TABLE impression_notes DROP COLUMN edited_at')
            con.execute("UPDATE impression_notes SET text='用户原先改过的内容',confirmed=1 WHERE user_message=?",(uid,))
        db.initialize()
        db.initialize()
        note = self.request()['impression']
        self.assertEqual(note['source_kind'],'user_edit')
        self.assertEqual(note['source'],'用户原先改过的内容')
        self.assertIsNone(note['source_at'])
        self.assertFalse(self.con.execute('PRAGMA foreign_key_check').fetchall())

    def test_source_and_account_cascades_survive_reinitialization(self):
        uid, thread, _ = self.chat()
        q = self.post('open')['question']
        self.post('answer', id=q['id'], answer='我的回答')
        self.post('edit',id=uid,text='我只想出门走走。')
        db.initialize()
        self.assertEqual(impressions.context(self.con,'a')['impression']['text'],'我只想出门走走。')
        self.request('DELETE','/conversations/'+thread,user='b',status=404)
        self.request('DELETE','/conversations/'+thread)
        self.assertIsNone(self.request().get('impression'))
        self.assertIsNone(impressions.context(self.con,'a')['impression'])
        self.assertEqual(self.request()['answers'][0]['answer'],'我的回答')
        self.post('edit',id=uid,text='旧来源',status=409)
        with self.con:
            self.con.execute("DELETE FROM accounts WHERE id='a'")
        for table in ('impression_days','impression_questions','impression_notes'):
            self.assertEqual(self.con.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0)
        self.assertFalse(self.con.execute('PRAGMA foreign_key_check').fetchall())
