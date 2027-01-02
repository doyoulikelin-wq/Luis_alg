"""Offline deletion tests. No real account, socket, model or archive."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote
import uuid

import impressions
import memory_events
import server
import storage as db


class RetentionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db, 'DB', root / 'synthetic.sqlite3'))
        db.initialize()
        self.con = self.enterContext(closing(db.conn()))
        self.now = datetime.now(timezone.utc)
        with self.con as con:
            for owner in ('a', 'b'):
                con.execute("INSERT INTO accounts(id,username,password_digest) VALUES(?,?,'fake')", (owner, owner))
                con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",
                            (owner, owner))
                con.execute("INSERT INTO sessions VALUES(?,?,4102444800)", (db.token_hash(owner), owner))

    def say(self, text, reply='嗯。', *, account='a', thread=None):
        at = self.now.isoformat()
        with self.con as con:
            if not thread:
                thread = str(uuid.uuid4())
                con.execute("INSERT INTO conversations VALUES(?,?,'测试',?,?)", (thread, account, at, at))
            client = str(uuid.uuid4())
            for role, value in (('user', text), ('assistant', reply)):
                con.execute("INSERT INTO messages VALUES(?,?,?,?,?,'[]',?)",
                            (str(uuid.uuid4()), thread, client, role, value, at))
        return thread

    def request(self, verb, path, account='a'):
        request = SimpleNamespace(command=verb, path=server.PREFIX + path, headers={'Authorization': 'Bearer ' + account})
        return server.Handler.dispatch(request, self.con)

    def delete(self, thread, account='a'):
        self.assertEqual(self.request('DELETE', '/conversations/' + thread, account), {'ok': True})

    def recall(self, question='你还记得我的忌口吗？', account='a', thread='new'):
        view = memory_events.Recall(self.con, account, thread, question, self.now, None)
        self.archive = db.memory(self.con, account, thread, question, 'pending', recall=view)
        return view.dietary_preferences

    def test_disable_and_repeated_controls_survive_separate_deletions(self):
        self.say('记住我不吃香菜和芹菜。')
        self.delete(self.say('以后别再参考我的香菜忌口。'))
        self.assertEqual(self.recall(), ['我不吃芹菜'])
        first = self.say('删除我的忌口。')
        second = self.say('删除我的忌口。')
        self.delete(second)
        self.assertEqual(self.recall(), [])
        self.delete(first)
        self.assertEqual(self.recall(), [])

    def test_upgrade_existing_archive_reopen_restate_and_cascade(self):
        self.con.executescript("""DROP VIEW memory_messages;
            DROP TRIGGER memory_note_edit; DROP TRIGGER memory_answer_edit;
            DROP TABLE memory_answer_invalidations; DROP TABLE memory_invalidations;""")
        old = self.say('我不吃香菜。', '知道了，香菜。')
        command = self.say('请删除我不吃香菜这条记录。')
        db.initialize()
        db.initialize()
        self.assertEqual(self.recall(), [])
        self.delete(command)
        self.con = self.enterContext(closing(db.conn()))
        self.assertEqual(db.archive_version(self.con, 'a'), 1)
        self.assertEqual(self.recall(), [])
        self.assertNotIn('香菜', str(self.archive))
        self.assertEqual(db.recent_answers(self.con, old), [])
        self.assertEqual(len(self.request('GET', '/memory/search?q=' + quote('香菜'))['messages']), 2)
        self.assertEqual(db.turn_messages(self.con, old)[0]['content'], '我不吃香菜。')
        rows = self.con.execute('SELECT source,kept FROM memory_invalidations').fetchall()
        self.assertEqual(len(rows), 2)
        for uid, kept in rows:
            self.assertEqual(json.loads(kept), [])
            self.assertEqual(self.con.execute("SELECT conversation FROM messages WHERE id=?", (uid,)).fetchone()[0], old)
        self.say('我现在不吃香菜。')
        self.assertEqual(self.recall(), ['我现在不吃香菜'])
        self.delete(old)
        self.assertEqual(self.con.execute('SELECT count(*) FROM memory_invalidations').fetchone()[0], 0)
        self.assertFalse(self.con.execute('PRAGMA foreign_key_check').fetchall())

    def test_named_withdrawal_survives_deletion_without_erasing_new_or_unrelated_names(self):
        old = self.say('我的游戏昵称是明月。我的论坛昵称叫云帆。', '云帆很有意境。')
        self.say('还记得那个名字吗？', '云帆。', thread=old)
        self.say('同事的论坛昵称叫松风。', thread=old)
        command = self.say('别再记我的论坛昵称。')
        self.say('我的论坛昵称叫静海。')
        self.delete(command)
        self.recall('还记得我以前的昵称吗？', thread=old)
        self.assertNotIn('云帆', str(self.archive))
        for name in ('明月', '静海', '松风'):
            self.assertIn(name, str(self.archive))
        self.assertNotIn('云帆', str([dict(r) for r in db.recent_answers(self.con, old)]))

    def test_partial_removal_is_composable_and_corrects_only_the_target(self):
        old = self.say('我不吃芹菜和南瓜。我不吃豆腐。')
        self.delete(self.say('请忘记芹菜。'))
        self.assertEqual(self.recall(), ['我不吃南瓜', '我不吃豆腐'])
        self.delete(self.say('我现在能吃豆腐了。'))
        self.assertEqual(self.recall(), ['我不吃南瓜'])
        self.assertEqual(db.turn_messages(self.con, old)[0]['content'], '我不吃芹菜和南瓜。我不吃豆腐。')
        self.delete(self.say('更正一下，我不是不吃南瓜，是不吃芹菜。'))
        self.assertEqual(self.recall(), [])

    def test_replay_keeps_other_person_and_meal_sibling_in_a_large_archive(self):
        old = self.say('我不吃香菜，也不吃芹菜。我妹妹不吃香菜。')
        self.say('资料' * 25000)
        self.delete(self.say('我现在可以吃香菜了。'))
        self.assertEqual(self.recall(), ['我不吃芹菜'])
        self.assertIn('past_excerpts', self.archive)
        self.assertEqual(db.recent_answers(self.con, old)[0]['question'], '我不吃芹菜。我妹妹不吃香菜。')

    def test_memory_cannot_reinsert_an_external_excerpt_after_category_withdrawal(self):
        def ordinary(text):
            thread = self.say(text)
            with self.con as con:
                con.execute("""INSERT INTO answer_modes SELECT id,'renli' FROM messages
                               WHERE role='assistant' AND conversation=?""", (thread,))
            return thread

        source = ordinary('我有一个花园。我不爱看恐怖片。')
        self.recall('请推荐一部电影。')
        self.assertIn('恐怖片', str(self.archive))
        self.delete(ordinary('请删除我的观影偏好。'))
        self.recall('请推荐一部电影。')
        self.assertNotIn('恐怖片', str(self.archive))
        self.assertEqual(db.recent_answers(self.con, source)[0]['question'], '我有一个花园。')
        ordinary('我爱看喜剧片。')
        self.recall('请推荐一部电影。')
        self.assertIn('喜剧片', str(self.archive))

    def test_confirmed_sources_and_daily_answers_are_projected_without_overwriting_settings(self):
        old = self.say('我不吃花生和黄瓜。')
        with self.con as con:
            con.execute("""INSERT INTO impression_notes(account,user_message,text,source,confirmed)
                           SELECT 'a',id,content,content,1 FROM messages WHERE conversation=? AND role='user'""",
                        (old,))
            con.execute("INSERT INTO impression_days VALUES('a','2026-01-01',0)")
            con.execute("""INSERT INTO impression_questions VALUES('a','2026-01-01',1,'nickname',
                        '你的论坛昵称是什么？','[]','answered','秋水','2026-01-01')""")
        self.delete(self.say('请删除我的论坛昵称。请忘记花生。'))
        self.assertEqual(self.recall(), ['我不吃黄瓜'])
        original = impressions.context(self.con, 'a')
        projected = db.memory_preferences(self.con, 'a', original)
        self.assertEqual(projected['answers'], [])
        self.assertEqual(projected['impression']['source'], '我不吃黄瓜。')
        recall = memory_events.Recall(self.con, 'a', 'new', '还记得我的生活习惯吗？', self.now, None)
        companion = recall.preferences(self.con, 'a', original)
        self.assertNotRegex(str(companion), '花生|秋水')
        self.assertIn('黄瓜', str(companion))
        self.assertEqual(original['impression']['source'], '我不吃花生和黄瓜。')
        self.assertEqual(original['answers'][0]['answer'], '秋水')
        with self.con as con:
            con.execute("UPDATE impression_questions SET answer='春山' WHERE account='a'")
            con.execute("UPDATE impression_notes SET text='我不吃青椒。' WHERE account='a'")
        fresh = db.memory_preferences(self.con, 'a', impressions.context(self.con, 'a'))
        self.assertEqual(fresh['answers'][0]['answer'], '春山')
        self.assertEqual(self.recall(), ['我不吃青椒'])

    def test_scope_borrowed_device_quotes_and_repeated_source(self):
        self.say('我不吃韭菜。')
        self.say('我不吃韭菜。', account='b')
        self.say('我从不吃韭菜。')
        guest = self.say('我是机主的同事。')
        self.say('删除所有忌口。', thread=guest)
        self.delete(guest)
        for request in ('帮我把“删除我的忌口”翻译成英文。', '这次先别参考我的忌口。', '这次不用删。'):
            self.delete(self.say(request))
        self.assertIn('韭菜', str(self.recall()))
        command = self.say('我的忌口全都作废，我现在没有忌口了。')
        with self.assertRaises(db.Fault) as exc:
            self.delete(command, 'b')
        self.assertEqual(exc.exception.status, 404)
        self.assertEqual(db.archive_version(self.con, 'b'), 0)
        self.delete(command)
        self.assertEqual(self.recall(), [])
        self.assertEqual(self.recall(account='b'), ['我不吃韭菜'])

    def test_replacement_and_rollback(self):
        self.say('我点外卖一般要微辣。')
        command = self.say('把外卖口味从微辣改成完全不辣。')
        q = '给我推荐外卖。'
        self.assertIn('完全不辣', str(self.recall(q)))
        self.con.execute("""CREATE TEMP TRIGGER abort_delete BEFORE DELETE ON conversations
                          BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.delete(command)
        self.assertFalse(self.con.execute('SELECT 1 FROM memory_invalidations').fetchone())
        self.assertEqual(db.archive_version(self.con, 'a'), 0)
        self.con.execute('DROP TRIGGER abort_delete')
        self.delete(command)
        self.assertEqual(self.recall(q), [])
