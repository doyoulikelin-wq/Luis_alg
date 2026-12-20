"""Synthetic regressions for archive recall and session-scoped ActivityKit updates."""
import contextlib, json, subprocess, tempfile, time, unittest, uuid, threading
from pathlib import Path
from unittest.mock import patch
import island_updates as island
import storage as db
import admin_chat
import admin_view
import server


PROFILE = dict(year=2000,month=1,day=1,calendar='solar',hour_known=True,hour=12,minute=0,
               birthplace='北京',birth_timezone='Asia/Shanghai',leap_month=False,gender='female',
               birth_longitude=116.397)


class PrivateServiceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name);p=patch.object(db,'DB',self.dir/'archive.sqlite');p.start();self.addCleanup(p.stop)
        db.initialize();self.conn=db.conn();self.addCleanup(self.conn.close)
        self.now=int(time.time());self.exp=self.now+3*86400
        for user in ('u','other'):
            self.conn.execute('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,NULL)',(user,user,'test-only'))
            self.conn.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",(user,user))
            self.conn.execute('INSERT INTO sessions VALUES(?,?,?)',(user+'-digest',user,self.exp))
        self.conn.commit()
        self.config={'team_id':'ABCDE12345','key_id':'ABCDE67890','bundle_id':'com.guoxue.guigui'}

    def saved_profile(self):
        with self.conn:
            self.conn.execute("UPDATE accounts SET profile=? WHERE id='u'",(json.dumps(PROFILE),))

    def register(self,user='u',activity='island-1',windows=None):
        windows=windows if windows is not None else [{'at':self.now+5,'until':self.now+300,'analysis_input':None}]
        return island.register(self.conn,user,{'activity_id':activity,'token':'ab'*40,'environment':'sandbox','windows':windows},user+'-digest',self.exp)

    def test_short_archive_all_threads_in_order(self):
        c=self.conn
        for thread,user in [('one','u'),('two','u'),('private','other')]:c.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',(thread,user,'标题','now','now'))
        for i in range(40):
            c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',(str(i),'one' if i%2 else 'two',str(i),'user','曲社名称为青鹊' if i==3 else '第'+str(i)+'件往事','[]','now'))
        c.execute("INSERT INTO messages VALUES('foreign','private','private','user','另一用户','[]','now')");c.commit()
        context=db.memory(c,'u','two','那个弹奏团队的称呼？','none');self.assertEqual(len(context['archive']),40);self.assertEqual(context['archive'][3]['content'],'曲社名称为青鹊');self.assertNotIn('另一用户',str(context))

    def test_large_archive_old_match_at_end(self):
        c=self.conn;c.execute("INSERT INTO conversations VALUES('old','u','旧','0','0')")
        for i in range(700):c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',(str(i),'old',str(i),'user','山。'*900+'古琴名称是青鹊' if i==1 else '伙伴','[]','0'))
        c.commit();context=db.memory(c,'u','new','古琴名称','x');self.assertNotIn('archive',context);self.assertIn('青鹊',str(context))

    def test_feng_shui_detail_replay_memory_and_topic_boundary(self):
        c = self.conn
        c.execute("INSERT INTO conversations VALUES('one','u','卧室','0','0')")
        c.execute("INSERT INTO messages VALUES('q','one','1','user','床怎么摆？','[]','0')")
        c.execute("INSERT INTO messages VALUES('a','one','1','assistant','先看门。','[]','0')")
        detail = '先核实房门与床的相对位置。<script>'
        db.save_detail(c, 'a', detail)
        history = [db.as_message(r) for r in db.turn_messages(c, 'one')]
        self.assertNotIn('detail', history[0])
        self.assertEqual(history[1]['content'], '先看门。')
        self.assertEqual(history[1]['detail'], detail)
        self.assertEqual(history, [db.as_message(r) for r in db.turn_messages(c, 'one', '1')])
        page, _ = admin_chat.read_page(c, 'turns', '')
        self.assertIn('相对位置。&lt;script&gt;', admin_view.turn_card(page['turns'][0]))
        self.assertEqual(db.memory(c, 'other', 'two', '房门', 'x')['archive'], [])
        self.assertIn(detail, db.memory(c, 'u', 'one', '房门', 'x')['archive'][1]['content'])
        self.assertIsNone(db.last_feng_shui(c, 'two'))
        c.execute("INSERT INTO messages VALUES('q2','one','2','user','明天呢？','[]','1')")
        self.assertEqual(db.last_feng_shui(c, 'one'), {'question': '床怎么摆？', 'detail': detail})
        c.execute("INSERT INTO messages VALUES('a2','one','2','assistant','明天见。','[]','1')")
        self.assertIsNone(db.last_feng_shui(c, 'one'))
        self.assertNotIn('detail', db.as_message(db.turn_messages(c, 'one')[-1]))
        c.execute("DELETE FROM conversations WHERE id='one'")
        self.assertIsNone(c.execute('SELECT * FROM feng_shui_details').fetchone())

    def test_legacy_details_and_professional_followup(self):
        c = self.conn
        with c:
            c.execute("DROP TABLE feng_shui_details")
            c.execute("CREATE TABLE feng_shui_details (answer TEXT PRIMARY KEY REFERENCES messages(id) "
                      "ON DELETE CASCADE, detail TEXT NOT NULL)")
            c.execute("INSERT INTO conversations VALUES('t','u','追问','0','0')")
            c.execute("INSERT INTO messages VALUES('u1','t','1','user','床怎么摆？','[]','0')")
            c.execute("INSERT INTO messages VALUES('a1','t','1','assistant','先看门。','[]','0')")
            c.execute("INSERT INTO feng_shui_details VALUES('a1','先看卧室门的位置。')")
        db.initialize()
        self.assertEqual(db.last_feng_shui(c, 't'), {'question':'床怎么摆？','detail':'先看卧室门的位置。'})
        with c:
            c.execute("INSERT INTO messages VALUES('u2','t','2','user','下月财运呢？','[]','1')")
            c.execute("INSERT INTO messages VALUES('a2','t','2','assistant','留意回款时间。','[]','1')")
            db.save_detail(c, 'a2', '具体看流月和原局的关系。', kind='professional')
        db.initialize()
        self.assertIsNone(db.last_feng_shui(c, 't'))
        replay = db.as_message(db.turn_messages(c, 't', '2')[-1])
        self.assertEqual(replay['content'], '留意回款时间。')
        self.assertEqual(replay['detail'], '具体看流月和原局的关系。')
        self.assertEqual(replay, db.as_message(db.turn_messages(c, 't')[-1]))
        archive = db.memory(c, 'u', 't', '哪个月？', 'x')['archive']
        self.assertEqual(archive[-1]['content'], replay['content'] + '\n' + replay['detail'])
        self.assertEqual(db.memory(c, 'other', 'two', '回款', 'x')['archive'], [])
        c.execute("DELETE FROM conversations WHERE id='t'")
        self.assertFalse(c.execute('SELECT 1 FROM feng_shui_details').fetchone())

    def test_apns_unconfigured_never_stores(self):
        self.saved_profile()
        with patch.object(island,'configuration',return_value=None):
            self.assertFalse(self.register()['push_configured']);self.assertFalse(self.conn.execute('SELECT 1 FROM island_subscriptions').fetchone())

    def test_permission_cancel_and_expiry(self):
        self.saved_profile()
        with patch.object(island,'configuration',return_value=self.config):
            self.register()
            with self.assertRaises(db.Fault):self.register('other')
            with self.assertRaises(db.Fault):self.register(windows=[{'at':self.now,'until':0}])
            self.conn.execute("DELETE FROM sessions WHERE digest='u-digest'");self.conn.commit()
            self.assertIsNone(self.conn.execute('SELECT 1 FROM island_subscriptions').fetchone())
            with self.assertRaises(db.Fault):self.register()

    def test_worker_expiry_transport_and_logout_race(self):
        self.saved_profile()
        with patch.object(island,'configuration',return_value=self.config):self.register()
        sent=[]
        island.run_worker(self.conn,self.config,now=lambda:self.now+9,transport=lambda c,s,data:sent.append(data) or (200,''))
        self.assertEqual(len(sent),1);aps=sent[0]['aps'];self.assertEqual(aps['content-state'],{'phase':'idle','validUntilEpoch':float(self.now+300),'wave':1});self.assertEqual(aps['stale-date'],self.now+300)
        self.assertEqual(island.favorable({'current':{'status':'determined','alternatives':[{'elements':['金','水'],'primary':['金'],'secondary':['水']},{'elements':['土'],'primary':[],'secondary':[]}]}}),'主金、辅水 或 土')
        self.assertIsNone(island.favorable({'current':{'status':'undetermined'}}))
        # Native work and transport run without holding a SQL write transaction.
        native={'schema':'core-yongshen-input-0.1','input_origin':'external_pillars','pillars':{'year':'甲子','month':'丙寅','day':'甲子','hour':'甲子'},'samples':[]}
        self.conn.execute("UPDATE accounts SET profile=? WHERE id='u'",(json.dumps(dict(PROFILE,pillars=native['pillars'])),));self.conn.commit()
        with patch.object(island,'configuration',return_value=self.config):self.register(windows=[{'at':self.now,'until':self.now+100,'analysis_input':native}])
        def revoke(profile,request):
            with contextlib.closing(db.conn()) as other, other:other.execute("DELETE FROM sessions WHERE digest='u-digest'")
            return {}
        island.run_worker(self.conn,self.config,now=lambda:self.now+15,analyze=revoke,transport=lambda *args:self.fail('revoked registration was sent'))

    def test_delete_while_model_generates(self):
        token='synthetic-auth'; self.conn.execute('UPDATE sessions SET digest=? WHERE account=?',(db.token_hash(token),'u'))
        thread=str(uuid.uuid4());self.conn.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',(thread,'u','测试','0','0'));self.conn.commit()
        started,go=threading.Event(),threading.Event();result=[]
        def fake(*args,**kwargs):
            started.set();self.assertTrue(go.wait(3));return '合成回复',[]
        def pending():
            with contextlib.closing(db.conn()) as con:
                try:server.save_turn(con,token,'u',thread,{'content':'合成问题','client_id':'unique'})
                except db.Fault as error:result.append(error.status)
        with patch.object(server.advisory,'answer',fake):
            worker=threading.Thread(target=pending);worker.start();self.assertTrue(started.wait(3))
            h=object.__new__(server.Handler);h.command='DELETE';h.path='/guigui/api/v1/conversations/'+thread;h.headers={'Authorization':'Bearer '+token}
            self.assertEqual(h.dispatch(self.conn),{'ok':True});go.set();worker.join(3)
        self.assertEqual(result,[404]);self.assertFalse(self.conn.execute('SELECT 1 FROM messages WHERE conversation=?',(thread,)).fetchone())

    def test_message_uses_profile_revision_and_preserves_completed_retry(self):
        token='scope-test'
        thread=str(uuid.uuid4())
        c=self.conn
        with c:
            c.execute('UPDATE sessions SET digest=? WHERE account=?',(db.token_hash(token),'u'))
            c.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',(thread,'u','测试','0','0'))
        def profile_call(method,body=None):
            h=object.__new__(server.Handler)
            h.command=method
            h.path='/guigui/api/v1/profile'
            h.headers={'Authorization':'Bearer '+token}
            h.body=lambda limit:body
            return h.dispatch(c)
        missing=profile_call('GET')['profile_revision']
        p=PROFILE
        saved=profile_call('PUT',{'profile':p})
        self.assertNotEqual(missing,saved['profile_revision'])
        self.assertEqual(saved,profile_call('GET'))
        self.assertEqual(saved,profile_call('PUT',{'profile':p}))
        changed=profile_call('PUT',{'profile':dict(p,gender='male')})
        card = dict(day='庚申', timezone='Asia/Shanghai', score=72, suitable=['整理思路','稳步推进'],
                    avoid=['仓促决定','重复确认'])
        payload={'client_id':'m1','content':'我的首页运势分数是多少','profile_revision':saved['profile_revision'],
                 'daily_fortune':card}
        with (patch.object(db, 'stamp', return_value='2026-12-12T14:59:59Z'),
              patch.object(server.advisory,'answer',return_value=('合成回答',[])) as answer):
            with self.assertRaises(db.Fault) as error:server.save_turn(c,token,'u',thread,payload)
            self.assertEqual(error.exception.code,'profile_changed')
            self.assertFalse(c.execute('SELECT 1 FROM messages').fetchone())
            live=server.save_turn(c,token,'u',thread,dict(payload,profile_revision=changed['profile_revision']))
            replay=server.save_turn(c,token,'u',thread,payload)
            self.assertEqual(live,replay)
            answer.assert_called_once()
            self.assertEqual(answer.call_args.kwargs['daily_fortune']['score'], 72)
            server.save_turn(c,token,'u',thread,{'client_id':'m2','content':'今天宜什么？','daily_fortune':card})
            self.assertIsNone(answer.call_args.kwargs.get('daily_fortune'))
            with c:
                c.execute("UPDATE accounts SET profile=NULL WHERE id='u'")
            server.save_turn(c,token,'u',thread,dict(payload,client_id='m3',profile_revision=missing))
            self.assertIsNone(answer.call_args.args[2])
            self.assertIsNone(answer.call_args.kwargs.get('daily_fortune'))

    def test_daily_card_date_zone_and_four_character_phrases(self):
        card = dict(day='庚申', timezone='Asia/Shanghai', score=0, suitable=['整理思路','稳步推进'],
                    avoid=['仓促决定','重复确认'])
        before = server.advisory.instant('2026-12-12T14:59:59Z')
        cutover = server.advisory.instant('2026-12-12T15:00:00Z')
        self.assertEqual(server.current_daily_fortune(card, None, before)['score'], 0)
        self.assertIsNone(server.current_daily_fortune(card, None, cutover))
        self.assertEqual(server.current_daily_fortune(dict(card, day='辛酉', score=100), None, cutover)['score'], 100)
        self.assertIsNone(server.current_daily_fortune(card, {'timezone':'America/New_York'}, before))
        for changes in ({'score':True}, {'score':101}, {'score':-1}, {'score':50.5}, {'timezone':'invalid'},
                        {'suitable':['一条']}, {'avoid':['保持耐心','这是一段额外说明']}, {'text':'其他字段'}):
            with self.subTest(changes=changes):
                self.assertIsNone(server.current_daily_fortune(dict(card, **changes), None, before))


    def test_profile_longitude_legacy_clients_explicit_clear_and_bounds(self):
        token='longitude-test'
        with self.conn:
            self.conn.execute('UPDATE sessions SET digest=? WHERE account=?',(db.token_hash(token),'u'))
        p=dict(year=2000,month=12,day=22,calendar='solar',hour_known=False,
               birthplace='北京',birth_timezone='Asia/Shanghai',leap_month=False,gender='')
        def profile(method='GET', **updates):
            h=object.__new__(server.Handler)
            h.command=method
            h.path='/guigui/api/v1/profile'
            h.headers={'Authorization':'Bearer '+token}
            h.body=lambda limit:{'profile':dict(p,**updates)}
            return h.dispatch(self.conn)
        self.assertNotIn('birth_longitude',profile('PUT')['profile'])
        for value in (0,116.397,180,-180):
            self.assertEqual(profile('PUT',birth_longitude=value)['profile']['birth_longitude'],value)
        before=profile()
        for bad in (True,False,'116.397',float('nan'),float('inf'),-180.01,180.01,{},[]):
            with self.subTest(bad=bad),self.assertRaises(db.Fault) as raised:
                profile('PUT',birth_longitude=bad)
            self.assertEqual((raised.exception.status,raised.exception.code),(422,'invalid_profile'))
        self.assertEqual(profile(),before)
        self.assertEqual(profile('PUT'),before)
        self.assertEqual(profile('PUT',gender='female')['profile']['birth_longitude'],-180)
        for change in ({'birthplace':'上海'},{'birth_timezone':'Asia/Tokyo'},{'birth_longitude':None}):
            profile('PUT',birth_longitude=116.397)
            result=profile('PUT',**change)
            self.assertNotIn('birth_longitude',result['profile'])
            self.assertEqual(profile(),result)

    def test_jwt_with_throwaway_key(self):
        key=self.dir/'fixture.pem'; subprocess.run(['/usr/bin/openssl','ecparam','-name','prime256v1','-genkey','-noout','-out',str(key)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        with patch.object(island,'KEY',key):
            token=island.provider_token(self.config,self.now); self.assertEqual(token,island.provider_token(self.config,self.now+60))
        from base64 import urlsafe_b64decode
        head,claims,sig=token.split('.');self.assertEqual(len(urlsafe_b64decode(sig+'==')),64);self.assertEqual(json.loads(urlsafe_b64decode(claims+'=='))['iat'],self.now)

if __name__=='__main__':unittest.main()
