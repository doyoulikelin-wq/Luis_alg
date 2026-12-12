"""Lifecycle tests against a migrated archive and isolated SQLite connections."""
import concurrent.futures
import contextlib
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

import identity
import storage as db
import user_insights


class IdentityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        change=patch.object(db,'DB',Path(tmp.name)/'archive.sqlite')
        change.start()
        self.addCleanup(change.stop)
        self.con=db.conn()
        self.addCleanup(self.con.close)
        self.con.execute('CREATE TABLE accounts(id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, '
                         'password_digest TEXT NOT NULL, profile TEXT)')
        self.con.executescript(db.SCHEMA)
        with self.con:
            self.con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('legacy','reserved-owner',?,?)",
                             (db.digest('legacy-fixture-password'),json.dumps({'city':'fixture'})))
            self.con.execute("INSERT INTO sessions VALUES(?,'legacy',4102444800)",(db.token_hash('old-device'),))
            self.con.execute("INSERT INTO conversations VALUES('old','legacy','past','0','0')")
            self.con.execute("INSERT INTO messages VALUES('m','old','client','user','archive','[]','0')")
        db.initialize()
        self.registration={'username':'合成用户','phone':'+12025550101','password':secrets.token_urlsafe(18),
                           'privacy_version':identity.PRIVACY_VERSION,'consent':True}

    def owner(self):
        self.credentials={'username':'fixtureManager','phone':'+12025550103','password':secrets.token_urlsafe(24)}
        self.assertTrue(identity.set_owner(self.con,self.credentials))
        return identity.login(self.con,self.credentials,None)

    def faulty(self, code, fn, *args, **kwargs):
        with self.assertRaises(db.Fault) as caught:
            fn(*args,**kwargs)
        self.assertEqual(caught.exception.code,code)

    def test_migration_preserves_archive_and_signs_out_every_legacy_identity(self):
        self.assertEqual(self.con.execute("SELECT guide_completed FROM accounts WHERE id='legacy'").fetchone()[0],0)
        self.assertEqual(identity.facts(self.con)['user/disabled'],1)
        self.assertEqual(identity.facts(self.con)['inactive_sessions'],0)
        self.faulty('session_expired',db.authenticate,self.con,'old-device')
        self.faulty('invalid_login',identity.login,self.con,dict(username='reserved-owner',phone='+12025550100',password='legacy-fixture-password'),None)
        owner=self.owner()
        self.assertNotEqual(db.authenticate(self.con,owner['token'])['id'],'legacy')
        self.assertEqual(self.con.execute("SELECT content FROM messages WHERE conversation='old'").fetchone()[0],'archive')
        db.initialize()
        self.assertEqual(db.authenticate(self.con,owner['token'])['role'],'admin')
        self.assertEqual(identity.facts(self.con)['foreign_key_errors'],0)

    def test_owner_remains_isolated_and_configuration_is_idempotent(self):
        ordinary=identity.register(self.con,self.registration,None)
        person=db.authenticate(self.con,ordinary['token'])
        self.assertEqual(person['guide_completed'],0)
        self.faulty('identity_in_use',identity.set_owner,self.con,self.registration)
        self.assertEqual(db.authenticate(self.con,ordinary['token'])['role'],'user')
        admin=self.owner()
        self.assertEqual(admin['role'],'admin')
        self.assertFalse(identity.set_owner(self.con,self.credentials))
        self.assertEqual(db.authenticate(self.con,admin['token'])['role'],'admin')
        self.faulty('identity_in_use',identity.set_owner,self.con,self.credentials|{'phone':person['phone']})
        self.faulty('identity_in_use',identity.set_owner,self.con,self.credentials|{'username':person['username']})
        # SQLite rolls back failures, including access to the same account's previous sessions and profile.
        self.assertEqual(db.authenticate(self.con,admin['token'])['role'],'admin')
        self.assertEqual(db.authenticate(self.con,ordinary['token'])['id'],person['id'])
        updated=self.credentials|{'username':'fixtureManagerNew','password':secrets.token_urlsafe(30)}
        self.assertTrue(identity.set_owner(self.con,updated))
        self.faulty('session_expired',db.authenticate,self.con,admin['token'])
        self.faulty('invalid_login',identity.login,self.con,self.credentials,None)
        self.assertEqual(identity.login(self.con,updated,None)['role'],'admin')

    def test_upgrade_retires_v13_secrets_sessions_and_preserves_users(self):
        ordinary=identity.register(self.con,self.registration,None)
        person=db.authenticate(self.con,ordinary['token'])
        with self.con:
            self.con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('owner','OldOwner',?,?)",
                             (db.digest('previous-fixture-password'),'{"saved":true}'))
            self.con.execute("INSERT INTO identity_accounts(account,username_key,role,status,activation_digest) "
                             "VALUES('owner','oldowner','admin','active','old-hash')")
            self.con.execute("INSERT INTO sessions VALUES(?,'owner',4102444800)",(db.token_hash('v13-admin'),))
            self.con.execute('CREATE TABLE identity_resets(account TEXT PRIMARY KEY,code_digest TEXT,expires INTEGER)')
            self.con.execute('INSERT INTO identity_resets VALUES(?,?,?)',(person['id'],'retired-code',4102444800))
            # A v13 user issued a code already has an unusable password and no session.
            self.con.execute('UPDATE accounts SET password_digest=? WHERE id=?',(identity.DUMMY,person['id']))
            self.con.execute('DELETE FROM sessions WHERE account=?',(person['id'],))
        db.initialize()
        self.assertIsNone(self.con.execute("SELECT 1 FROM sqlite_master WHERE name='identity_resets'").fetchone())
        self.assertIsNone(self.con.execute("SELECT activation_digest FROM identity_accounts WHERE account='owner'").fetchone()[0])
        self.faulty('session_expired',db.authenticate,self.con,'v13-admin')
        self.assertEqual(user_insights.account_detail(self.con,person['id'])['password_state'],'needs_reset')
        admin=self.owner()
        self.assertEqual(db.authenticate(self.con,admin['token'])['id'],'owner')
        self.assertEqual(self.con.execute("SELECT profile FROM accounts WHERE id='owner'").fetchone()[0],'{"saved":true}')
        identity.reset_user(self.con,admin['token'],{'new_password':'new-fixture-password'},account=person['id'])
        self.assertEqual(user_insights.account_detail(self.con,person['id'])['password_state'],'set')
        self.assertEqual(identity.login(self.con,self.registration|{'password':'new-fixture-password'},None)['username'],person['username'])
        self.assertEqual(identity.facts(self.con)['foreign_key_errors'],0)

    def test_registration_identity_is_normalized_and_cannot_claim_privileges(self):
        form=self.registration|dict(username='Ａlice',phone='139 0000 0001',role='admin')
        self.faulty('consent_required',identity.register,self.con,form|dict(consent=False),None)
        self.faulty('consent_required',identity.register,self.con,form|dict(privacy_version='past'),None)
        self.faulty('identity_in_use',identity.register,self.con,form|dict(username='ｒＥＳＥＲＶＥＤ-owner'),None)
        self.faulty('weak_password',identity.register,self.con,form|dict(password='1234'),None)
        self.faulty('invalid_phone',identity.register,self.con,form|dict(phone='999'),None)
        session=identity.register(self.con,form,None)
        self.assertEqual((session['role'],session['phone']),('user','+8613900000001'))
        self.faulty('identity_in_use',identity.register,self.con,form|dict(username='bob'),None)
        self.faulty('identity_in_use',identity.register,self.con,form|dict(username='alice',phone='+12025550105'),None)
        for bad in [{k:v for k,v in form.items() if k!='phone'},form|dict(username='wrong'),form|dict(password='wrong')]:
            self.faulty('invalid_login',identity.login,self.con,bad,None)
        lower=identity.login(self.con,form|dict(username='alice',phone=session['phone']),None)
        self.assertNotEqual(lower['token'],session['token'])
        self.assertEqual(lower['username'],'Alice')
        a=db.authenticate(self.con,lower['token'])
        self.assertNotEqual(a['password_digest'],form['password'])
        self.assertTrue(db.matches(form['password'],a['password_digest']))
        self.assertEqual(self.con.execute('SELECT privacy_version,consented_at FROM identity_accounts WHERE account=?',(a['id'],)).fetchone()[0],identity.PRIVACY_VERSION)

    def test_three_field_signup_has_default_without_claiming_notice_or_explicit_preference(self):
        form={k:self.registration[k] for k in ('username','phone','password')}
        session=identity.register(self.con,form,None)
        account=db.authenticate(self.con,session['token'])['id']
        row=self.con.execute('SELECT privacy_version,consented_at FROM identity_accounts WHERE account=?',(account,)).fetchone()
        self.assertEqual(tuple(row),(None,None))
        self.assertTrue(user_insights.consent(self.con,account))
        self.assertIsNone(self.con.execute('SELECT 1 FROM usage_consent WHERE account=?',(account,)).fetchone())

    def test_recovery_without_account_disclosure_and_only_verified_admin_reset(self):
        admin=self.owner(); token=admin['token']
        session=identity.register(self.con,self.registration,None)
        me=db.authenticate(self.con,session['token'])
        form={k:self.registration[k] for k in ['phone','username']}|{'message':'测试留言'}
        self.faulty('invalid_contact',identity.request_recovery,self.con,form|{'phone':'invalid'},None)
        for wrong in (dict(username='absent'),dict(phone='+12025550199'),self.credentials):
            self.assertEqual(identity.request_recovery(self.con,form|wrong,None),{'ok':True})
        unmatched=identity.recovery_inbox(self.con,token,'')
        self.assertEqual(unmatched['pending_count'],3)
        for item in unmatched['items']:
            self.assertIsNone(item['account_id'])
            self.assertTrue(item['phone'] and item['username'])
            self.faulty('account_unmatched',identity.reset_user,self.con,token,{'new_password':'never-applied'},
                        request=item['id'])
            identity.reset_user(self.con,token,{},request=item['id'],dismiss=True)
        self.assertEqual(identity.recovery_inbox(self.con,token,'')['pending_count'],0)
        self.faulty('invalid_message',identity.request_recovery,self.con,form|{'message':' '*3},None)
        for msg in ('第一条留言','第一条留言'):
            self.assertEqual(identity.request_recovery(self.con,form|{'message':msg},None),{'ok':True})
        first=identity.recovery_inbox(self.con,token,'status=pending&limit=1')
        self.assertEqual(len(first['items']),1)
        request=first['items'][0]
        self.assertEqual((request['account_id'],request['message'],request['phone']),(me['id'],'第一条留言',me['phone']))
        self.assertEqual(first['pending_count'],1)
        self.assertIsNone(request['resolved_at'])
        other=identity.login(self.con,self.registration,None)
        self.faulty('admin_only',identity.recovery_inbox,self.con,session['token'],'')
        self.faulty('admin_only',identity.reset_user,self.con,session['token'],{},request=request['id'],dismiss=True)
        self.faulty('weak_password',identity.reset_user,self.con,token,{'new_password':'short'},request=request['id'])
        self.assertEqual(db.authenticate(self.con,other['token'])['id'],me['id'])
        self.assertEqual(identity.reset_user(self.con,token,{},request=request['id'],dismiss=True),{'ok':True})
        self.assertEqual(db.authenticate(self.con,session['token'])['id'],me['id'])
        self.faulty('request_closed',identity.reset_user,self.con,token,{},request=request['id'],dismiss=True)
        self.assertEqual(identity.recovery_inbox(self.con,token,'status=resolved')['items'][0]['status'],'dismissed')
        identity.request_recovery(self.con,form,None)
        rid=identity.recovery_inbox(self.con,token,'')['items'][0]['id']
        form2={'new_password':secrets.token_urlsafe(30)}
        self.assertEqual(identity.reset_user(self.con,token,form2,request=rid),{'ok':True})
        self.faulty('request_closed',identity.reset_user,self.con,token,form2,request=rid)
        for t in (other['token'],session['token']):
            self.faulty('session_expired',db.authenticate,self.con,t)
        self.faulty('invalid_login',identity.login,self.con,self.registration,None)
        closed=identity.recovery_inbox(self.con,token,'status=resolved&limit=1')
        self.assertEqual((closed['pending_count'],closed['items'][0]['status']),(0,'resolved'))
        older=identity.recovery_inbox(self.con,token,'status=resolved&limit=1&cursor='+closed['next_cursor'])
        self.assertEqual(older['items'][0]['id'],request['id'])
        self.assertNotIn(form2['new_password'],str(closed))
        new=identity.login(self.con,self.registration|dict(password=form2['new_password']),None)
        acct=db.authenticate(self.con,new['token'])
        self.faulty('reset_unavailable',identity.reset_user,self.con,token,form2,account='legacy')
        self.faulty('reset_unavailable',identity.reset_user,self.con,token,form2,account=db.authenticate(self.con,token)['id'])
        identity.request_recovery(self.con,form,None)
        direct=secrets.token_urlsafe(30)
        self.assertEqual(identity.reset_user(self.con,token,{'new_password':direct},account=acct['id']),{'ok':True})
        self.faulty('session_expired',db.authenticate,self.con,new['token'])
        new=identity.login(self.con,self.registration|dict(password=direct),None)
        self.assertEqual(identity.recovery_inbox(self.con,token,'')['pending_count'],0)
        self.faulty('wrong_password',identity.delete_account,self.con,new['token'],db.authenticate(self.con,new['token']),{'password':'wrong'})
        acct=db.authenticate(self.con,new['token'])
        with self.con:
            self.con.execute("INSERT INTO conversations VALUES('new',?,'new','0','0')",(acct['id'],))
            self.con.execute("INSERT INTO messages VALUES('newmsg','new','client','user','private','[]','0')")
        identity.delete_account(self.con,new['token'],acct,{'password':direct})
        self.faulty('session_expired',db.authenticate,self.con,new['token'])
        for table in ('chat_logins','identity_recovery_requests'):
            self.assertIsNone(self.con.execute('SELECT 1 FROM '+table+' WHERE account=?',(acct['id'],)).fetchone())
        self.assertIsNone(self.con.execute("SELECT 1 FROM messages WHERE id='newmsg'").fetchone())
        self.assertEqual(identity.facts(self.con)['foreign_key_errors'],0)

    def test_change_password_invalidates_all_sessions(self):
        first=identity.register(self.con,self.registration,None)
        second=identity.login(self.con,self.registration,None)
        user=db.authenticate(self.con,first['token'])
        body={'old_password':self.registration['password'],'new_password':'new-fixture-password'}
        identity.change_password(self.con,first['token'],user,body)
        for session in (first,second):
            self.faulty('session_expired',db.authenticate,self.con,session['token'])
        self.faulty('invalid_login',identity.login,self.con,self.registration,None)
        self.assertEqual(identity.login(self.con,self.registration|dict(password=body['new_password']),None)['username'],first['username'])

    def test_concurrent_registration_has_one_account_and_one_session(self):
        def attempt(_):
            with contextlib.closing(db.conn()) as con:
                try:return identity.register(con,self.registration,None)['role']
                except db.Fault as ex:return ex.code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as threads:
            self.assertCountEqual(threads.map(attempt,range(2)),['user','identity_in_use'])
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM sessions').fetchone()[0],1)
