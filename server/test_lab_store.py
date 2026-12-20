import contextlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import advisory
import lab_store as lab
import storage as db


PILLARS = dict(year='己卯', month='丙子', day='戊午', hour='戊午')
BIRTH = dict(calendar='solar',year=2000,month=1,day=7,hour=12,minute=0,hour_known=True,
             gender='female',birthplace='上海',birth_timezone='Asia/Shanghai')


class LabStoreTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / 'archive.sqlite'
        stack.enter_context(patch.object(db, 'DB', self.path))
        db.initialize()
        self.con = stack.enter_context(contextlib.closing(db.conn()))
        with self.con:
            self.con.executemany("INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,'x',?)",
                                 [('a','精确测试',json.dumps(BIRTH)),('b','其他测试',None)])
        self.sid = lab.create_session(self.con,'a')['session']['id']
        self.other = lab.create_session(self.con,'b')['session']['id']

    def send(self, client='message-1', content='这句🙂文字，下一行\n测试'):
        with patch.object(advisory,'answer',return_value=('甲🙂乙\n甲🙂乙',[])):
            return lab.send_turn(self.con,'a',self.sid,dict(client_id=client,content=content))

    def expect_fault(self, status, function, *args, **kwargs):
        with self.assertRaises(db.Fault) as result:
            function(*args, **kwargs)
        self.assertEqual(result.exception.status, status)

    def test_blank_legacy_and_manual_chart_inputs(self):
        legacy = lab.get_session(self.con,'a',self.sid)['session']
        self.assertEqual(legacy['chart_source'],'saved_profile')
        self.assertEqual(legacy['pillars'], dict(year='己卯',month='丁丑',day='甲子',hour='庚午'))
        now = datetime.fromisoformat('2026-12-02T16:28:00+08:00')
        original = BIRTH | {'pillars':legacy['pillars']}
        profile,native,observation = lab.chart_input(original,legacy['pillars'],'saved_profile',ZoneInfo('Asia/Shanghai'),now)
        self.assertEqual(profile, original)
        sample = native['samples'][0]['pillars']
        self.assertEqual({k:sample[k] for k in ('year','month','day','hour')},
                         {'year':'丙午','month':'己亥','day':'庚戌','hour':'甲申'})
        self.assertTrue(lab.reading_context.valid_pillar(sample['luck']))
        self.assertEqual(observation['timezone'],'Asia/Shanghai')
        self.assertGreater(datetime.fromisoformat(observation['valid_until'].replace('Z','+00:00')), now)
        self.assertEqual(lab.saved_pillars({'pillars':PILLARS,'hour_known':False}),
                         {k:v for k,v in PILLARS.items() if k!='hour'})
        self.assertEqual(lab.get_session(self.con,'b',self.other)['session']['pillars'], {})
        self.expect_fault(422, lab.update_chart,self.con,'a',self.sid,{'pillars':{'year':'甲丑'}})
        changed = lab.update_chart(self.con,'a',self.sid,{'pillars':PILLARS})
        self.assertEqual(changed['session']['chart_source'],'manual')
        self.assertEqual(json.loads(self.con.execute('SELECT profile FROM accounts WHERE id="a"').fetchone()[0]),BIRTH)
        active,native,observation = lab.chart_input(original,PILLARS,'manual',ZoneInfo('Asia/Shanghai'),now)
        self.assertEqual(active,{'pillars':PILLARS,'hour_known':True})
        self.assertEqual(native['samples'],[])
        self.assertIn('日柱戊午',advisory.profile_answer(active,[]))
        self.assertNotIn('2000',advisory.profile_answer(active,[]))

    def test_feng_shui_retry_and_follow_up(self):
        first = dict(client_id='door',content='从风水看，入户门怎么选？')
        reply = ('先看看内外通路。', [], '请补充门外走廊和门内通道的位置。')
        with patch.object(lab.feng_shui, 'select', return_value=True) as select, \
             patch.object(lab.feng_shui, 'answer', side_effect=[db.Fault(502,'busy','重试'),reply,reply]) as answer:
            self.expect_fault(502,lab.send_turn,self.con,'a',self.sid,first)
            turn = lab.send_turn(self.con,'a',self.sid,first)
            self.assertEqual(lab.send_turn(self.con,'a',self.sid,first),turn)
            self.assertEqual(answer.call_count,2)
            select.assert_called_with(first['content'],None)
            lab.send_turn(self.con,'a',self.sid,dict(client_id='more',content='门外是走廊呢？'))
            select.assert_called_with('门外是走廊呢？',{'question':first['content'],'detail':reply[2]})
            self.assertEqual(answer.call_args.args[1]['archive'][-1]['content'],reply[0]+'\n'+reply[2])
        lab.update_chart(self.con,'a',self.sid,dict(pillars=PILLARS))
        with patch.object(lab.feng_shui, 'select', return_value=False) as select:
            self.assertIsNone(self.send('new','新问题')['detail'])
            select.assert_called_once_with('新问题',None)

    def test_layout_decline_beats_adjacent_detail_and_model(self):
        detail = '先别移动工位。\n\n靠墙但反光，可先试转屏幕。'
        with patch('streaming.model_text', return_value='好，先不聊了。'), patch.object(
                advisory, 'model_json', side_effect=[
                {'detail': detail, 'source_ids':['seat']}, {'summary':'立刻移动工位。'},
                {'route':'feng_shui'}]):
            first = lab.send_turn(self.con,'a',self.sid,dict(client_id='1',content='按风水看我的工位？'))
            self.assertEqual(first['assistant'], '先别移动工位。')
            self.assertEqual(first['detail'], detail)
            second = lab.send_turn(self.con,'a',self.sid,dict(client_id='2',content='别再讲风水了'))
            self.assertIsNone(second['detail'])
            self.assertEqual(second['assistant'], '好，先不聊了。')

    def test_model_context_is_scoped_and_snapshot_is_immutable(self):
        with self.con:
            self.con.execute("INSERT INTO conversations VALUES('app','a','App only','t','t')")
            self.con.execute("INSERT INTO messages VALUES('msg','app','c','user','绝密APP记忆','[]','t')")
        seen = []
        def answer(question,memory,profile,native,**_):
            seen.append((memory,profile,native))
            return '测试回答', []
        with patch.object(advisory, 'answer',side_effect=answer):
            first = lab.send_turn(self.con,'a',self.sid,dict(client_id='one',content='测试第一轮'))
            repeat = lab.send_turn(self.con,'a',self.sid,dict(client_id='one',content='测试第一轮'))
            self.assertEqual(first,repeat)
            self.expect_fault(409,lab.send_turn,self.con,'a',self.sid,dict(client_id='one',content='其他文字'))
            lab.send_turn(self.con,'a',self.sid,dict(client_id='two',content='继续测试'))
            lab.update_chart(self.con,'a',self.sid,dict(pillars=PILLARS))
            third = lab.send_turn(self.con,'a',self.sid,dict(client_id='three',content='现在的盘'))
        self.assertEqual(len(seen),3)
        self.assertEqual(seen[0][0]['archive'],[])
        self.assertEqual([r['content'] for r in seen[1][0]['archive']],['测试第一轮','测试回答'])
        self.assertEqual(seen[2][0]['archive'],[])
        self.assertNotIn('绝密APP记忆',str(seen))
        self.assertNotEqual(first['pillars'],third['pillars'])
        self.assertEqual(first['chart_source'],'saved_profile')
        self.assertEqual(third['native_input']['pillars'],PILLARS)
        self.assertEqual(self.con.execute('SELECT count(*) FROM messages').fetchone()[0],1)
        self.assertEqual(self.con.execute('SELECT count(*) FROM conversations').fetchone()[0],1)

    def test_utf16_anchors_comments_provenance_and_idempotency(self):
        turn = self.send()
        q = dict(turn_id=turn['id'],role='assistant',start=6,end=8,quote='🙂',client_id='sel1')
        # 甲=1, 🙂=2, 乙=1, LF=1, 甲=1: second emoji begins at six UTF-16 units.
        anchor = lab.add_anchor(self.con,'a',self.sid,q)
        self.assertEqual(anchor['number'],1)
        self.assertEqual(lab.add_anchor(self.con,'a',self.sid,q),anchor)
        self.expect_fault(422,lab.add_anchor,self.con,'a',self.sid,q|{'start':7,'end':8})
        self.expect_fault(409,lab.add_anchor,self.con,'a',self.sid,q|{'start':1,'end':3})
        self.expect_fault(422,lab.add_anchor,self.con,'a',self.sid,q|{'quote':'不同内容'})
        first = lab.add_anchor(self.con,'a',self.sid,q|{'client_id':'sel2','start':0,'end':4,'quote':'甲🙂乙'})
        overlap = lab.add_anchor(self.con,'a',self.sid,q|{'client_id':'sel3','start':1,'end':4,'quote':'🙂乙'})
        self.assertEqual((first['number'],overlap['number']),(2,3))
        second_turn = self.send('s2','另一个问题')
        comment = dict(turn_id=second_turn['id'],content='两处对照 [1] [2]',refs=[1,2,1],client_id='note1')
        out = lab.add_comment(self.con,'a',self.sid,comment)
        self.assertEqual(out['refs'],[1,2])
        self.assertEqual(lab.add_comment(self.con,'a',self.sid,comment),out)
        self.assertEqual((out['session_id'],out['turn_id']),(self.sid,second_turn['id']))
        self.assertTrue(out['created_at'].endswith('Z'))
        self.expect_fault(409,lab.add_comment,self.con,'a',self.sid,comment|{'content':'内容不同'})
        self.expect_fault(422,lab.add_comment,self.con,'a',self.sid,comment|{'refs':[4]})
        self.expect_fault(404,lab.add_comment,self.con,'b',self.sid,comment)
        self.expect_fault(404,lab.add_comment,self.con,'b',self.other,comment)
        self.expect_fault(404,lab.add_anchor,self.con,'b',self.sid,q)
        self.assertEqual(lab.get_session(self.con,'b',self.sid,all_users=True)['comments'],[out])

    def test_retry_revoked_and_concurrent_generation(self):
        started = threading.Event()
        release = threading.Event()
        results = []
        def wait_answer(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(4))
            return '线程完成', []
        def worker():
            with contextlib.closing(db.conn()) as con:
                results.append(lab.send_turn(con,'a',self.sid,dict(client_id='busy',content='并行')))
        with patch.object(advisory,'answer',side_effect=wait_answer):
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(started.wait(4))
                self.expect_fault(409,lab.send_turn,self.con,'a',self.sid,dict(client_id='busy',content='并行'))
                self.expect_fault(409,lab.update_chart,self.con,'a',self.sid,dict(pillars=PILLARS))
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(results[0]['assistant'],'线程完成')
        counter = []
        def access(con):
            counter.append(con)
            if len(counter)==2:
                raise db.Fault(401,'session_expired','expired')
        with patch.object(advisory,'answer',return_value=('丢弃',[])):
            self.expect_fault(401,lab.send_turn,self.con,'a',self.sid,dict(client_id='fail',content='重试'),check_access=access)
        failed = lab.get_session(self.con,'a',self.sid)['turns'][-1]
        self.assertIsNone(failed['assistant'])
        self.assertEqual(failed['status'],'failed')
        retried = self.send('fail','重试')
        self.assertEqual(retried['id'],failed['id'])
        self.assertEqual(retried['status'],'completed')
        self.assertEqual(len(lab.get_session(self.con,'a',self.sid)['turns']),2)

    def test_existing_history_migration_and_mixed_precision_pages(self):
        turn = self.send()
        with patch.object(lab, 'activity_time', return_value=turn['answered_at']):
            comment = lab.add_comment(self.con,'a',self.sid,{'turn_id':turn['id'],'content':'已有评注'})
        # Recreate the schema and second-resolution timestamps of the prior release.
        with self.con:
            self.con.execute('ALTER TABLE lab_comments DROP COLUMN edited_at')
            self.con.execute('ALTER TABLE lab_turns DROP COLUMN detail')
            self.con.execute('ALTER TABLE lab_sessions DROP COLUMN latest_activity')
            self.con.execute('UPDATE lab_sessions SET updated_at=?',(comment['created_at'],))
        lab.initialize(self.con)
        lab.initialize(self.con)
        migrated = lab.get_session(self.con,'a',self.sid)
        self.assertEqual(migrated['turns'], [turn])
        self.assertEqual(migrated['comments'],[comment])
        self.assertEqual(migrated['session']['latest_activity']['comment_id'],comment['id'])
        with patch.object(lab,'activity_time',return_value=comment['created_at'][:-1]+'.123456Z'):
            newest = lab.create_session(self.con,'b')['session']['id']
        ids = []
        cursor = None
        while True:
            page = lab.list_sessions(self.con,'b',all_users=True,cursor=cursor,limit=1)
            ids.extend(item['id'] for item in page['sessions'])
            cursor = page['next_cursor']
            if not cursor:
                break
        self.assertEqual(ids,[newest,self.other,self.sid])
        self.expect_fault(422,lab.list_sessions,self.con,'b',cursor='invalid')
        self.expect_fault(422,lab.update_title,self.con,'a',self.sid,{'title':'  '})
        self.expect_fault(422,lab.update_title,self.con,'a',self.sid,{'title':'文'*161})

    def test_pagination_snapshot_cascade_and_recovery(self):
        lab.create_session(self.con,'a')
        page = lab.list_sessions(self.con,'a',limit=1)
        self.assertTrue(page['next_cursor'])
        second = lab.list_sessions(self.con,'a',limit=1,cursor=page['next_cursor'])
        self.assertIsNone(second['next_cursor'])
        self.assertEqual(second['sessions'][0]['id'],self.sid)
        self.assertEqual(len(lab.list_sessions(self.con,'b',all_users=True)['sessions']),3)
        turn = self.send()
        lab.add_comment(self.con,'a',self.sid,dict(turn_id=turn['id'],content='评论'))
        lab.add_anchor(self.con,'a',self.sid,dict(turn_id=turn['id'],role='assistant',start=0,end=1,quote='甲'))
        with self.con:
            self.con.execute('BEGIN')
            lab.get_session(self.con,'a',self.sid)
            self.assertTrue(self.con.in_transaction)
        with self.con:
            self.con.execute("UPDATE lab_turns SET status='running',attempt='dead',lease_until=0 WHERE id=?",(turn['id'],))
            self.assertEqual(lab.get_session(self.con,'a',self.sid)['turns'][0]['error_code'],'interrupted')
            lab.recover_attempts(self.con)
            self.assertEqual(self.con.execute('SELECT status FROM lab_turns').fetchone()[0],'failed')
            self.con.execute('DELETE FROM accounts WHERE id=?',('a',))
        for table in ('lab_turns','lab_comments','lab_anchors'):
            self.assertEqual(self.con.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertEqual(len(lab.list_sessions(self.con,'b',all_users=True)['sessions']),1)


if __name__ == '__main__':
    unittest.main()
