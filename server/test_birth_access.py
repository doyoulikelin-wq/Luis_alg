"""Account-scoped onboarding and App profile integration, on isolated SQLite."""
import contextlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import advisory
import island_updates
import server
import storage


PILLARS = dict(year='己卯',month='丙子',day='戊午',hour='戊午')
PROFILE = dict(date_known=True,calendar='solar',year=2000,month=1,day=1,leap_month=False,
               hour_known=True,hour=12,minute=0,gender='female',birth_country='CN',
               birth_province='上海市',birth_city='上海市',birth_district='黄浦区',birth_address='测试路1号',
               birthplace='上海市黄浦区',birth_timezone='Asia/Shanghai',birth_longitude=121.484321,pillars=PILLARS)
NATIVE = dict(schema='core-yongshen-input-0.1', input_origin='external_pillars', pillars=PILLARS, samples=[])


class BirthAccessTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage,'DB',root/'accounts.sqlite'))
        storage.initialize()
        self.con=self.enterContext(contextlib.closing(storage.conn()))
        with self.con:
            for acct in ('member','other'):
                self.con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)',(acct,acct,'unused'))
                self.con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",(acct,acct))
                self.con.execute('INSERT INTO sessions VALUES(?,?,?)',(storage.token_hash(acct),acct,4102444800))
        self.thread=self.call('POST','/conversations')['conversation']['id']

    def call(self, method='GET', path='/profile', body=None, token='member'):
        h=object.__new__(server.Handler)
        h.client_address=('127.0.0.1', 33333)
        h.path=server.PREFIX+path
        h.command=method
        h.headers={'Authorization':'Bearer '+token}
        h.body=lambda limit:body or {}
        return h.dispatch(self.con)

    def save(self, profile):
        return self.call('PUT','/profile',{'profile':profile})

    def send(self, question, client, **other):
        return self.call('POST','/conversations/'+self.thread+'/messages',
                         dict(client_id=client,content=question,**other))['message']['content']

    def test_guide_is_per_account_persistent_and_independent_of_revisions(self):
        self.assertIs(self.call()['guide_completed'],False)
        before=self.save(PROFILE)
        for bad in (False,1,'true',None):
            with self.assertRaises(storage.Fault):
                self.call('PUT','/guide',{'guide_completed':bad})
        for _ in range(2):
            self.assertEqual(self.call('PUT','/guide',{'guide_completed':True}),{'guide_completed':True})
        storage.initialize()
        self.assertEqual(self.call(),dict(before,guide_completed=True))
        self.assertIs(self.call(token='other')['guide_completed'],False)
        self.assertIs(self.save(dict(PROFILE,gender='male'))['guide_completed'],True)

    def test_invalid_civil_and_lunar_dates_do_not_replace_profile(self):
        before=self.save(dict(PROFILE,year=2000,month=2,day=29))
        for changes in (dict(month=2,day=31),dict(year=2001,month=2,day=29),
                        dict(calendar='lunar',year=2023,month=2,day=30,leap_month=True),
                        dict(calendar='lunar',year=2024,month=2,leap_month=True),
                        dict(year=2024,month=3,day=10,hour=2,birth_timezone='America/New_York'),
                        dict(birth_timezone='Not/AZone'),dict(birth_country='CHN'),dict(birth_address='址'*257)):
            with self.subTest(changes=changes),self.assertRaises(storage.Fault) as error:
                self.save(dict(PROFILE,**changes))
            self.assertEqual(error.exception.code,'invalid_profile')
        self.assertEqual(self.call(),before)
        lunar=dict(PROFILE,calendar='lunar',year=2023,month=2,day=29,leap_month=True)
        self.assertEqual(self.save(lunar)['profile'],lunar)

    def test_every_missing_field_disables_analysis_shape_and_island(self):
        cases=[('出生日期',dict(date_known=False)),('性别',dict(gender='')),
               ('出生时分',dict(hour_known=False)),('出生地',dict(birthplace='')),
               ('出生地区',dict(birth_province='')),('出生地区',dict(birth_city='')),
               ('出生地区',dict(birth_district='')),('出生时区',dict(birth_timezone='')),
               ('出生地经度',dict(birth_longitude=None))]
        with (patch.object(advisory,'analyze',side_effect=AssertionError('incomplete chart')),
              patch.object(advisory,'model_json',return_value={'route':'personal','chart_request':'self'})):
            for i,(field,change) in enumerate(cases):
                with self.subTest(field=field):
                    saved=self.save(dict(PROFILE,**change))
                    self.assertNotIn('pillars',saved['profile'])
                    self.assertEqual(saved,self.call())
                    self.assertEqual(advisory.missing_birth_fields(saved['profile']),[field])
                    for submit in (lambda:self.call('POST','/analysis',{'analysis_input':NATIVE}),
                                   lambda:self.call('POST','/island',{'activity_id':'a'}),
                                   lambda:self.send('为我解答这个信息。','shape',shape_context={'version':2})):
                        with self.assertRaises(storage.Fault) as error:
                            submit()
                        self.assertEqual(error.exception.code,'incomplete_profile')
                        self.assertIn(field,error.exception.message)
                    self.assertIn(field,self.send('我的喜用是什么？',str(i),analysis_input=NATIVE))
        self.assertTrue(self.call('POST','/island',{'activity_id':'a','end':True})['ok'])

    def test_confirmed_location_survives_calls_and_clearing_it_revokes_the_cached_chart(self):
        current=self.save(PROFILE)
        self.assertEqual(current['profile'],PROFILE)
        ref=dict(version=2,mode='explicit',layer='natal',screen='map',timezone='Asia/Shanghai',
                 observed_at='2000-01-01T04:00:00Z',profile_revision=current['profile_revision'])
        self.assertIn('己卯、丙子、戊午、戊午',self.send('为我解答这个信息。','full',shape_context=ref))
        with patch.object(advisory,'analyze',return_value={'status':'ready'}) as analyze:
            self.call('POST','/analysis',{'analysis_input':NATIVE,'hour_known':True})
            analyze.assert_called_once_with(PROFILE,NATIVE,True)
        now=int(time.time())
        with patch.object(island_updates,'configuration',return_value={}):
            self.call('POST','/island',dict(activity_id='a',token='aa'*40,environment='sandbox',
                      windows=[dict(at=now,until=now+3600,analysis_input=NATIVE)]))
        self.assertEqual(self.call(),current)
        self.assertTrue(self.con.execute('SELECT 1 FROM island_subscriptions').fetchone())
        cleared=self.save({k:v for k,v in PROFILE.items() if k!='birth_longitude'})
        self.assertNotEqual(cleared['profile_revision'],current['profile_revision'])
        self.assertNotIn('birth_longitude',cleared['profile'])
        self.assertFalse(self.con.execute('SELECT 1 FROM island_subscriptions').fetchone())
        self.assertIn('出生地经度',self.send('刚才的星图里哪一行亮了？','follow'))
        restored=self.save(PROFILE)
        self.assertEqual(restored['profile'],PROFILE)
        ref['profile_revision']=restored['profile_revision']
        self.assertIn('己卯、丙子、戊午、戊午',self.send('为我解答这个信息。','restored',shape_context=ref))

    def test_overseas_city_and_public_calendar_lookup(self):
        abroad=dict(PROFILE,birth_country='US',birth_province='California',birth_city='Los Angeles',
                    birthplace='美国 加利福尼亚州 洛杉矶',birth_timezone='America/Los_Angeles',birth_longitude=-118.2437)
        del abroad['birth_district']
        self.assertEqual(self.save(abroad)['profile'],abroad)
        self.assertFalse(advisory.missing_birth_fields(abroad))
        self.save(dict(abroad,birth_city=''))
        with patch.object(advisory,'model_json',return_value={'route':'chat'}), \
             patch.object(advisory,'compose',return_value=('历法',[])) as writer:
            self.send('今日干支是什么？','calendar',observation_context={'timezone':'Asia/Shanghai'})
            data=writer.call_args.args[0]
            self.assertEqual(data['calendar_now']['timezone'],'Asia/Shanghai')
            self.assertFalse(data['saved_profile'])
            self.assertFalse(data['chart_reading']['natal'])

    def test_placeholder_and_stale_observation_never_enter_writer_or_admin_snapshot(self):
        self.save(dict(PROFILE,date_known=False))
        with patch.object(advisory,'model_json',return_value={'route':'profile','fields':['date']}):
            self.assertIn('出生日期尚未填写',self.send('我的生日？','date'))
        with patch.object(advisory,'model_json',return_value={'route':'chat'}), \
             patch.object(advisory,'compose',return_value=('聊点什么？',[])) as writer:
            self.assertEqual(self.send('嗨','plain',analysis_input=NATIVE),'聊点什么？')
            facts=writer.call_args.args[0]['saved_profile']
            for key in ('year','day','month','pillars','birth_address'):
                self.assertNotIn(key,facts)
            self.assertEqual(facts['birth_longitude'],PROFILE['birth_longitude'])
        for row in self.con.execute('SELECT chart_json FROM chat_attempts'):
            snapshot=json.loads(row[0])
            self.assertIsNone(snapshot['natal'])
            self.assertIsNone(snapshot['submitted_natal'])
            self.assertIsNone(snapshot['flow'])
