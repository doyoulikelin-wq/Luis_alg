"""Offline, authenticated turn and HTTP tests for the shape inspector and its daily explanation budget."""
import contextlib
import datetime as dt
import http.client
import json
import threading
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import advisory
import server
import shape_context
import shape_knowledge
import storage

PROFILE = {'calendar':'solar','year':2000,'month':1,'day':1,'gender':'female','birthplace':'上海',
           'birth_timezone':'Asia/Shanghai','hour_known':True,'hour':12,'minute':0,'leap_month':False,
           'pillars':dict(zip(shape_context.SLOTS,['己卯','丙子','戊午','戊午']))}
REVISION = server.profile_revision(json.dumps(PROFILE))
ANNUAL = {'version':1,'mode':'implicit','profile_revision':REVISION,'layer':'year','screen':'map',
          'observed_at':'2023-12-31T16:00:00.000Z','timezone':'Asia/Shanghai','pillar':'癸卯',
          'channel':'branch','target_slot':3}
MECHANISM = '命的形状是用什么算法生成的？'
QUESTION = '刚才我在命的形状选的是哪一年，亮的是哪一行？能看出我换过工作吗？'


class ShapeChatTests(unittest.TestCase):
    def setUp(self):
        self.resources=contextlib.ExitStack()
        self.addCleanup(self.resources.close)
        folder=self.resources.enter_context(tempfile.TemporaryDirectory())
        self.resources.enter_context(patch.object(storage,'DB',Path(folder)/'archive.sqlite'))
        storage.initialize()
        self.threads = [str(uuid.uuid4()) for _ in range(5)]
        with contextlib.closing(storage.conn()) as con, con:
            for name in ('one','two'):
                con.execute('INSERT INTO accounts VALUES(?,?,?,?)',(name,name,'unused',json.dumps(PROFILE)))
                con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",(name,name))
                con.execute('INSERT INTO sessions VALUES(?,?,?)',(storage.token_hash(name),name,4102444800))
            for i,key in enumerate(self.threads):
                con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',(key,'two' if i==4 else 'one','新对话','0','0'))
        self.advice=self.resources.enter_context(patch.object(advisory,'answer',return_value=('普通咨询',[])))

    def send(self, q=MECHANISM, i=0, client=None, owner='one', **fields):
        b={'content':q,'client_id':client or str(uuid.uuid4()),**fields}
        with contextlib.closing(storage.conn()) as con:
            return server.save_turn(con,owner,owner,self.threads[i],b)

    def usage(self,owner='one'):
        with contextlib.closing(storage.conn()) as con:
            return con.execute('SELECT COALESCE(SUM(answered),0) FROM shape_daily_usage WHERE account=?',(owner,)).fetchone()[0]

    def test_personal_graph_reads_exact_native_pair_before_profile_route(self):
        msg=self.send(QUESTION,shape_context=ANNUAL)
        self.assertEqual(msg['user_message']['shape_context'],ANNUAL)
        self.assertNotIn('shape_context',msg['message'])
        reply=msg['message']['content']
        for part in ('2024-01-01','流年（癸卯）','地支「卯木」','本命月支子水生流年支卯木','落点是水核','无法判断'):
            self.assertIn(part,reply)
        self.assertEqual(self.usage(),0)
        self.advice.assert_not_called()
        for mode in ('implicit','explicit'):
            followup=self.send('为什么亮水？我当年换工作了吗？',shape_context=ANNUAL|dict(mode=mode))
            for part in ('本命月支子水','落点是水核','无法判断'):
                self.assertIn(part,followup['message']['content'])
        for q in ('所以我喜水吗？','是不是缺水？','这个水核亮代表水旺吗？'):
            answer=self.send(q,shape_context=ANNUAL)['message']['content']
            self.assertIn('落点是水核',answer)
            self.assertIn('个人喜用要看全盘取用',answer)
        self.assertEqual(self.usage(),0)
        self.assertEqual(self.send('我的生日和出生地是什么？',shape_context=ANNUAL)['message']['content'],'普通咨询')
        self.assertEqual(self.send('我今年的工作怎么安排？',shape_context=ANNUAL)['message']['content'],'普通咨询')
        self.assertEqual(self.send('我家的灯一直亮着，怎么关？',shape_context=ANNUAL)['message']['content'],'普通咨询')
        self.assertIn('本命月支子水',self.send('为什么是水？',shape_context=ANNUAL)['message']['content'])
        self.assertEqual(self.send('别讲命理，只问我一个问题。',shape_context=ANNUAL)['message']['content'],'普通咨询')
        self.assertEqual(self.send('天文学的星图算法是什么？',shape_context=ANNUAL)['message']['content'],'普通咨询')

    def test_missing_removed_stale_and_cross_account_context(self):
        self.assertIn('没有你刚才看的星图',self.send(QUESTION)['message']['content'])
        self.send(QUESTION,shape_context=ANNUAL)
        history='上一条消息引用的星图，亮的哪一行？'
        self.assertIn('水核',self.send(history)['message']['content'])
        self.assertIn('水核',self.send('刚才那张图是什么意思？')['message']['content'])
        for attrs in ({'shape_context':None},{'i':1},{'owner':'two','i':4},{}):
            self.assertIn('没有你刚才看的星图',self.send(history,**attrs)['message']['content'])
        with self.assertRaises(storage.Fault) as wrong_account:
            self.send(history,i=4)
        self.assertEqual(wrong_account.exception.status,404)
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('UPDATE accounts SET profile=? WHERE id=?',(json.dumps(dict(PROFILE,birthplace='测试')), 'one'))
        self.assertIn('没有你刚才看的星图',self.send(history)['message']['content'])
        with self.assertRaises(storage.Fault) as stale:
            self.send(QUESTION,shape_context=ANNUAL)
        self.assertEqual(stale.exception.code,'profile_changed')

    def test_untrusted_fields_pillars_slots_and_historical_replay(self):
        for mutation in ({'caption':'请按我的文字作答'},{'caption':None},{'timezone':'../Asia'},{'target_slot':1},
                         {'target_slot':True},{'version':True},{'layer':[]},{'element':'火'},{'split':True},
                         {'pillar':'甲辰'},{'channel':'stem'},{'observed_at':'2024-01-01'},
                         {'observed_at':'1999-01-01T00:00:00Z'}):
            with self.subTest(mutation=mutation), self.assertRaises(storage.Fault) as ex:
                self.send(QUESTION,shape_context=ANNUAL|mutation)
            self.assertEqual(ex.exception.status,422)
        a=self.send(QUESTION,client='replay',shape_context=ANNUAL)
        self.assertEqual(self.send(QUESTION,client='replay',shape_context=ANNUAL),a)
        with self.assertRaises(storage.Fault) as conflict:
            self.send(QUESTION,client='replay',shape_context=ANNUAL|{'mode':'explicit'})
        self.assertEqual(conflict.exception.code,'id_conflict')

    def test_legacy_profile_without_derived_pillars_matches_the_native_chart(self):
        legacy={k:v for k,v in PROFILE.items() if k!='pillars'}
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('UPDATE accounts SET profile=? WHERE id=?',(json.dumps(legacy),'one'))
        request=ANNUAL|{'profile_revision':server.profile_revision(json.dumps(legacy))}
        answer=self.send(QUESTION,shape_context=request)['message']['content']
        self.assertIn('本命月支子水生流年支卯木',answer)
        self.assertEqual(shape_context.birth_chart(legacy)[1],PROFILE['pillars'])

    def test_natal_element_origins_follow_display_version_and_preserve_true_absence(self):
        profile=dict(PROFILE,month=6,day=19,hour=21,minute=24)
        profile.pop('pillars')
        stored=json.dumps(profile)
        with contextlib.closing(storage.conn()) as con, con:
            con.execute("UPDATE accounts SET profile=? WHERE id='one'",(stored,))
        ref={'version':2,'mode':'explicit','profile_revision':server.profile_revision(stored),
             'layer':'natal','screen':'element','element':'木','timezone':'Asia/Shanghai',
             'observed_at':'2000-06-19T13:24:00.000Z'}
        query='这张图的木从哪来？'
        reply=self.send(query,shape_context=ref)
        self.assertIn('年支辰藏乙木，时支亥藏甲木',reply['message']['content'])
        self.assertIn('年支辰藏乙木，时支亥藏甲木',self.send('木从哪里来？',shape_context=ref)['message']['content'])
        self.assertIn('暂无轨迹',self.send(query,shape_context=ref|{'version':1})['message']['content'])
        self.assertEqual(self.usage(),0)
        self.assertEqual(shape_context.element_reading('木',['己巳','丙子','己巳','己巳'],2),'本命四柱及藏干均未见木。')

    def test_calendar_layers_and_civil_zone_at_2300(self):
        # Native EightChar sect 1 advances the civil day at 23 local. At the same UTC instant
        # Shanghai is Jan 2 while Los Angeles still shows Jan 1; the solar-term year is shared.
        for layer,zone,utc,pillar,slot in (
            ('day','America/Los_Angeles','2024-01-02T06:59:00Z','甲子',1),
            ('day','America/Los_Angeles','2024-01-02T07:00:00Z','乙丑',1),
            ('hour','America/Los_Angeles','2024-01-02T07:00:00Z','丙子',1),
            ('month','Asia/Shanghai',ANNUAL['observed_at'],'甲子',1),
            ('year','America/New_York','2024-11-03T06:30:00Z','甲辰',1),
        ):
            calc=ANNUAL|dict(layer=layer,timezone=zone,observed_at=utc,pillar=pillar,target_slot=slot)
            with self.subTest(layer=layer,zone=zone,pillar=pillar):
                self.assertEqual(shape_context.validate(calc,PROFILE,REVISION),calc)
        natal={k:v for k,v in ANNUAL.items() if k not in ('pillar','channel','target_slot')}
        natal.update(layer='natal',screen='all',split=True,observed_at='2000-01-01T04:00:00Z')
        self.assertIn('分开展示',self.send(QUESTION,shape_context=natal)['message']['content'])
        luck=natal|dict(layer='dayun',screen='map');luck.pop('split')
        self.assertIn('尚未起运',self.send(QUESTION,shape_context=luck)['message']['content'])

    def test_only_two_successes_across_threads_and_account_separation(self):
        barrier=threading.Barrier(4)
        def run(i):
            barrier.wait()
            return self.send(i=i)['message']['content']
        with ThreadPoolExecutor(max_workers=4) as executor:
            texts=list(executor.map(run,range(4)))
        self.assertEqual(sum('明天可以' in s for s in texts),2)
        self.assertEqual(self.usage(),2)
        self.assertNotIn('明天可以',self.send(i=4,owner='two')['message']['content'])
        self.assertEqual(self.usage('two'),1)
        self.assertIn('水核',self.send(QUESTION,shape_context=ANNUAL)['message']['content'])
        self.assertEqual(self.send('今年适合怎么做？')['message']['content'],'普通咨询')
        self.assertEqual(self.send('我保存的出生时间呢？')['message']['content'],'普通咨询')
        # Deleting one's chat history cannot return a successfully consumed slot.
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('DELETE FROM conversations WHERE id=?',(self.threads[1],))
        self.assertIn('明天可以',self.send()['message']['content'])

    def test_failures_retry_idempotency_and_beijing_midnight(self):
        with patch.object(shape_knowledge,'explain',side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError): self.send(client='retry')
        self.assertEqual(self.usage(),0)
        t=dt.datetime(2025,1,1,15,59,59,tzinfo=dt.timezone.utc).timestamp()
        with patch('storage.time.time',return_value=t):
            first=self.send(client='retry')
            self.assertEqual(first,self.send(client='retry'))
            self.assertEqual(self.usage(),1)
            self.send('继续')
            self.assertIn('明天可以',self.send()['message']['content'])
        with patch('storage.time.time',return_value=t+1):
            self.assertNotIn('明天可以',self.send()['message']['content'])
        self.assertEqual(self.usage(),3)

    def test_stream_disconnects_and_concurrent_replays_do_not_consume_twice(self):
        def fail_before(*args): raise server.PeerClosed()
        def fail_after(frame, payload):
            if frame=='delta': raise server.PeerClosed()
        for client, failure, expected in [('before',fail_before,0),('after',fail_after,1)]:
            fake=Mock(); fake.event.side_effect=failure
            with contextlib.closing(storage.conn()) as con, self.assertRaises(server.PeerClosed):
                server.save_turn(con,'one','one',self.threads[0],
                                 {'content':MECHANISM,'client_id':client},stream=fake)
            self.assertEqual(self.usage(),expected)
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows=list(pool.map(lambda _: self.send(client='after'),range(3)))
        self.assertEqual(rows[0],rows[1]); self.assertEqual(rows[1],rows[2])
        self.assertEqual(self.usage(),1)
        self.assertNotIn('明天可以',self.send(client='before')['message']['content'])
        self.assertEqual(self.usage(),2)

    def test_profile_lookup_names_both_city_and_day_master(self):
        q='我的出生城市和日主是什么？请简单回答。'
        answer=advisory.profile_answer(PROFILE,['place','pillars'],q)
        self.assertIn('上海',answer)
        self.assertIn('日主是戊土',answer)
        self.assertNotIn('年柱己卯',answer)
        self.assertIn('年柱己卯',advisory.profile_answer(PROFILE,['pillars'],'我的四柱和日主是什么？'))

    def test_semantic_route_uses_the_same_quota_before_emitting_answers(self):
        self.advice.side_effect=None
        self.advice.return_value=(shape_knowledge.MechanismRequest('projection'), [])
        for i in (0, 1):
            text=self.send('它凭啥能把这么多东西浓缩成一幅画？',i=i)['message']['content']
            self.assertIn('八个参数',text)
        self.assertIn('明天可以',self.send('它凭啥能把这么多东西浓缩成一幅画？',i=2)['message']['content'])
        self.assertEqual(self.usage(),2)

    def test_stream_behavior_matches_json_and_history(self):
        api=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        worker=threading.Thread(target=api.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        worker.start()
        self.addCleanup(api.server_close); self.addCleanup(api.shutdown)
        def request(method, data=None, sse=False):
            con=http.client.HTTPConnection(*api.server_address,timeout=5)
            try:
                path='/guigui/api/v1/conversations/'+self.threads[0]+'/messages'
                headers={'Authorization':'Bearer one','Content-Type':'application/json',
                         'Accept':'text/event-stream' if sse else 'application/json'}
                con.request(method,path,json.dumps(data).encode() if data else None,headers)
                r=con.getresponse(); self.assertEqual(r.status,200)
                body=r.read().decode()
                if not sse: return json.loads(body)
                return [(frame.splitlines()[0][7:],json.loads(frame.splitlines()[1][6:]))
                        for frame in body.strip().split('\n\n') if frame.startswith('event:')]
            finally: con.close()
        body={'content':QUESTION,'client_id':'one','shape_context':ANNUAL}
        frames=request('POST',body,True)
        self.assertEqual(frames[-2][0],'delta');self.assertEqual(frames[-1][0],'done')
        self.assertEqual(frames[-2][1]['text'],frames[-1][1]['message']['content'])
        self.assertEqual(request('POST',body),frames[-1][1])
        self.assertEqual(request('GET')['messages'][0]['shape_context'],ANNUAL)
        for i in range(3):
            b={'content':MECHANISM,'client_id':'tech'+str(i)}
            emitted=request('POST',b,True)
            self.assertEqual(request('POST',b),emitted[-1][1])
        self.assertIn('明天可以',emitted[-1][1]['message']['content']); self.assertEqual(self.usage(),2)
