"""Birth input and chart revisions on an isolated in-memory testing workspace."""
import contextlib
import json
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import identity
import lab_api
import lab_store
import storage as db


BIRTH = dict(calendar='solar', year=2000, month=1, day=1, leap_month=False, hour_known=True,
             hour=12, minute=0, gender='female', birth_country='CN', birth_province='上海市',
             birth_city='上海市', birth_district='黄浦区')
NEW_YORK = dict(birth_country='US',birth_province='New York',birth_city='New York City',birth_district='')


class LabBirthTest(unittest.TestCase):
    def setUp(self):
        self.con = self.enterContext(contextlib.closing(sqlite3.connect(':memory:')))
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        identity.initialize(self.con)
        lab_store.initialize(self.con)
        self.original = json.dumps(dict(BIRTH, day=7, birth_timezone='Asia/Shanghai', birth_address='App-only'))
        with self.con:
            self.con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('a','test','x',?)",
                             (self.original,))
            self.con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('a','test','user','active')")
            self.con.execute("INSERT INTO sessions VALUES(?,'a',4102444800)",(db.session_digest('a',scope='lab'),))
        self.sid = lab_store.create_session(self.con,'a')['session']['id']
        self.path = 'sessions/'+self.sid

    def request(self, path, method='GET', data=None, token='a'):
        handler = SimpleNamespace(command=method,headers={'Host':'lab.test','Origin':'https://lab.test'},
                                  cookie_token=lambda _:token, body=lambda:data)
        return lab_api.route(handler,self.con,urlsplit(lab_api.API+path),rate=None,auth_capacity=None,
                             model_capacity=contextlib.nullcontext)

    def save(self, **changes):
        return self.request(self.path+'/chart','PUT',{'birth':BIRTH | changes})['session']

    def test_options_authenticated_and_scoped_by_country(self):
        with self.assertRaises(db.Fault) as error:
            self.request('chart-options',token=None)
        self.assertEqual(error.exception.status,401)
        options = self.request('chart-options')
        self.assertIn('US',options['countries'])
        self.assertEqual(options['regions']['上海市']['上海市']['黄浦区']['zone'],'Asia/Shanghai')
        self.assertLess(options['lunar_months']['2023'][1][2],0)
        us = self.request('chart-options?country=US')
        self.assertEqual(us['regions']['New York']['New York City']['']['zone'],'America/New_York')
        with self.assertRaises(db.Fault):
            self.request('chart-options?country=XX')

    def test_birth_is_private_and_revisions_follow_more_than_pillars(self):
        self.con.execute('ALTER TABLE lab_sessions DROP COLUMN birth_profile')
        lab_store.initialize(self.con)
        self.assertNotIn('birth',self.request(self.path)['session'])
        session = self.save()
        self.assertEqual(session['pillars'],dict(year='己卯',month='丙子',day='戊午',hour='戊午'))
        self.assertEqual(session['chart_source'],'birth')
        self.assertEqual(self.save()['revision'],session['revision'])
        self.assertEqual(self.request(self.path)['session']['birth'],BIRTH)
        self.assertNotIn('birth',lab_store.get_session(self.con,'admin',self.sid,all_users=True)['session'])
        self.assertNotIn('birth',self.request('sessions')['sessions'][0])
        with patch('advisory.answer',return_value=('已回答',[])) as answer:
            self.request(self.path+'/turns','POST',dict(content='看大运',client_id='first'))
            _,_,profile,native = answer.call_args.args
            self.assertEqual(profile['birthplace'],'上海市黄浦区')
            self.assertNotIn('birth_address',profile)
            self.assertEqual(native['pillars'],session['pillars'])
            self.assertTrue(native['samples'][0]['pillars']['luck'])
            changed = self.save(gender='male')
            self.assertEqual(changed['revision'],session['revision']+1)
            self.request(self.path+'/turns','POST',dict(content='看新盘',client_id='second'))
            self.assertTrue(callable(answer.call_args.kwargs['on_delta']))
            self.assertEqual(answer.call_args.args[1]['archive'],[])
            self.assertEqual(answer.call_args.args[2]['gender'],'male')
            manual = self.request(self.path+'/chart','PUT',{'pillars':session['pillars']})['session']
            self.assertEqual(manual['chart_source'],'manual')
            self.assertNotIn('birth',manual)
            self.request(self.path+'/turns','POST',dict(content='看手填盘',client_id='third'))
            self.assertNotIn('birthplace',answer.call_args.args[2])
        self.assertEqual(self.con.execute('SELECT profile FROM accounts').fetchone()[0],self.original)

    def test_explicit_manual_pillars_never_reuse_the_matching_app_profile(self):
        saved = self.request(self.path)['session']
        body = {'pillars':saved['pillars']}
        self.assertEqual(saved['chart_source'],'saved_profile')
        fresh = self.request('sessions','POST',body)['session']
        self.assertEqual(fresh['chart_source'],'manual')
        manual = self.request(self.path+'/chart','PUT',body)['session']
        self.assertEqual(manual['revision'],saved['revision']+1)
        self.assertEqual(manual['chart_source'],'manual')
        self.assertEqual(self.request(self.path+'/chart','PUT',body)['session'],manual)
        with patch('advisory.answer',return_value=('已回答',[])) as answer:
            self.request(self.path+'/turns','POST',dict(content='看手填盘',client_id='same'))
            self.assertEqual(answer.call_args.args[2],dict(body,hour_known=True))

    def test_manual_gender_is_scoped_to_this_revision_and_never_supplies_a_birthday(self):
        pillars = self.request(self.path)['session']['pillars']
        session = self.request('sessions','POST',dict(pillars=pillars,gender='male'))['session']
        path = 'sessions/'+session['id']
        self.assertEqual(self.request(path)['session']['gender'],'male')
        self.assertNotIn('birth',session)
        self.assertNotIn('gender',lab_store.get_session(self.con,'admin',session['id'],all_users=True)['session'])
        with patch('advisory.answer',return_value=('已回答',[])) as answer:
            for i, gender in enumerate(('male','female','')):
                body = dict(pillars=pillars,gender=gender)
                changed = self.request(path+'/chart','PUT',body)['session']
                self.assertEqual(changed['revision'],session['revision']+i)
                self.assertEqual(changed.get('gender',''),gender)
                self.request(path+'/turns','POST',dict(content='看手填盘',client_id='manual'+str(i)))
                _, memory, profile, native = answer.call_args.args
                self.assertEqual(memory['archive'],[])
                self.assertEqual(profile,dict(pillars=pillars,hour_known=True) | ({'gender':gender} if gender else {}))
                self.assertEqual(native['samples'],[])
        with self.assertRaises(db.Fault) as error:
            self.request(path+'/chart','PUT',dict(pillars=pillars,gender='invalid'))
        self.assertEqual(error.exception.status,422)
        self.assertEqual(self.request(path)['session']['revision'],session['revision']+2)
        self.assertEqual(self.con.execute('SELECT profile FROM accounts').fetchone()[0],self.original)

    def test_leap_month_unknown_hour_timezone_and_invalid_dates(self):
        lunar = self.save(calendar='lunar',year=2023,month=2,day=1,leap_month=True)
        self.assertEqual(lunar['pillars'],self.save(year=2023,month=3,day=22)['pillars'])
        unknown = self.save(hour_known=False,hour=23,minute=59,gender='')
        self.assertEqual(unknown['pillars'],dict(year='己卯',month='丙子',day='戊午'))
        self.assertEqual(unknown['birth']['hour'],12)
        # The same local time in Shanghai and New York straddles the instant of Lichun.
        civil = dict(year=2024,month=2,day=4,hour=10)
        self.assertEqual(self.save(**civil)['pillars']['year'],'癸卯')
        ny = self.save(**civil, **NEW_YORK)
        self.assertEqual(ny['pillars']['year'],'甲辰')
        for changes in (dict(year=2024,month=2,day=30),dict(year=2100),dict(leap_month=True),
                        dict(calendar='lunar',year=2024,month=2,leap_month=True),dict(birth_district='缺失'),
                        dict(hour=True),dict(birth_timezone='UTC'),
                        dict(NEW_YORK,year=2024,month=3,day=10,hour=2)):
            with self.subTest(changes=changes), self.assertRaises(db.Fault) as exc:
                self.save(**changes)
            self.assertEqual(exc.exception.status,422)
        self.assertEqual(self.request(self.path)['session'],ny)
