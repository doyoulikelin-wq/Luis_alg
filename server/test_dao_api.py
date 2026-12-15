"""Exercise the same handler as /guiguillm, including its cookies and export gates."""
from unittest import TestCase
from unittest.mock import patch
import json
import lab_api
import test_lab_api as lab

BASE = lab.BASE
ONE = {'mode': 'basic', 'people': [{'pillars': '丙戌 庚子 己亥 癸酉'.split(), 'gender': 'male'}]}
RESULT = {'assistant': '先看日支。', 'citations': [], 'insights': {'status': '待复核'},
          'evidence': {'versions': {'dao': 'test'}, 'display': {'target': '2028年'}}}


class DaoHTTP(TestCase):
    setUp = lab.LabHTTP.setUp
    http = lab.LabHTTP.http
    sign = lab.LabHTTP.sign
    ok = lab.LabHTTP.ok

    def test_desk_and_voice_gate(self):
        for name in ('dao.js', 'dao.css', 'dao_voice.js', ''):
            status, h, body = self.http('GET', '/guiguillm/' + name)
            self.assertEqual(status, 200)
            self.assertEqual(h['Cache-Control'], 'no-store')
            if not name:
                self.assertIn('data-dao-new="pair"', body)
                self.assertIn('data-dao-new="basic"', body)
        path = BASE+'dao/voice'
        self.assertEqual(self.http('POST', path, {})[0], 401)
        user, _ = self.sign('register', self.tester)
        with patch.object(lab_api.dao_voice,'transcribe',return_value={'text':'四柱'}) as decode:
            self.assertEqual(self.http('POST', path, {}, user, origin='https://elsewhere.test')[0],403)
            self.assertEqual(self.http('GET', path, cookie=user)[0],405)
            decode.assert_not_called()
            self.assertEqual(self.ok('POST','dao/voice',user,{})['text'],'四柱')
        self.assertEqual(self.ok('GET','dao/sessions',user)['total'],0)
        self.assertEqual(self.http('POST',path,{},user)[0],415)

    def test_isolated_exports_admin_and_owner(self):
        user, _ = self.sign('register', self.tester)
        other, _ = self.sign('register', dict(self.tester, username='reviewerB', phone='+12025550160'))
        admin, _ = self.sign('login', self.owner)
        self.assertEqual(self.ok('POST','dao/chart',user,ONE['people'][0])['pillars'][1], '庚子')
        self.assertEqual(self.ok('GET','dao/sessions',user)['total'],0)
        session = self.ok('POST','dao/sessions',user,ONE)['session']
        sid = session['id']
        path = 'dao/sessions/'+sid
        self.assertEqual(self.ok('GET','dao/sessions?mode=basic&limit=1',user)['total'],1)
        self.assertEqual(self.ok('GET','dao/sessions?mode=pair',user)['total'],0)
        self.assertEqual(self.ok('GET','sessions',user)['total'],0)
        self.assertEqual(self.ok('GET','dao/sessions',other)['total'],0)
        for route in (path, path+'/export'):
            self.assertEqual(self.http('GET',BASE+route,cookie=other)[0],404)
        for route in ('admin/dao/export','admin/'+path,'admin/'+path+'/export'):
            self.assertEqual(self.http('GET',BASE+route,cookie=user)[0],403)
        self.assertEqual(self.http('POST',BASE+'admin/'+path+'/turns',{},admin)[0],405)
        self.assertEqual(self.http('POST',BASE+path+'/title',{'title':'不可代改'},admin)[0],404)
        self.assertEqual(self.ok('POST',path+'/title',user,{'title':'日支与月干'})['session']['title'],'日支与月干')
        body = {'content':'先看日支还是月干？','client_id':'test-1','input_mode':'mixed'}
        with patch('dao_dialogue.answer',return_value=RESULT) as fn:
            first = self.ok('POST',path+'/turns',user,body)
            self.assertEqual(first['id'],self.ok('POST',path+'/turns',user,body)['id'])
            self.assertNotIn('evidence',first)
            self.assertEqual(first['display']['target'],'2028年')
            fn.assert_called_once()
        self.assertEqual(self.ok('GET','admin/dao/sessions',admin)['total'],1)
        for route,who in [(path+'/export',user),('admin/'+path+'/export',admin),('admin/dao/export',admin)]:
            payload = self.ok('GET',route,who)
            turn = payload['sessions'][0]['turns'][0]
            self.assertEqual(turn['session_id'],sid)
            self.assertEqual(turn['evidence'],RESULT['evidence'])
            self.assertEqual(turn['user'],body['content'])
            self.assertNotIn(self.tester['phone'],json.dumps(payload))
            self.assertNotIn(self.tester['password'],json.dumps(payload))
        self.assertEqual(self.ok('GET','admin/export',admin)['sessions'],[])
