"""Model monitoring and individual reveals use the live HTTP contract and fake files."""
import collections
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import model_pool
import test_admin_chat


class ModelAccess(unittest.TestCase):
    http = test_admin_chat.AdminChatTest.http

    def setUp(self):
        test_admin_chat.AdminChatTest.setUp(self)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.files = [root / name for name in ('first', 'second', 'third', 'last')]
        for p in self.files:
            p.write_text('example-private-' + p.name)
        self.stack.enter_context(patch.dict(os.environ, GUIGUI_MODEL_POOL='1',
            GUIGUI_OPENAI_KEY=str(self.files[0]),
            GUIGUI_OPENAI_BACKUPS=os.pathsep.join(map(str,self.files[1:3])),
            GUIGUI_MODEL_KEY=str(self.files[3])))
        self.stack.enter_context(patch.multiple(model_pool, _HEALTH={}, _EVENTS=collections.deque()))

    def test_authorization_and_origin(self):
        route = '/admin/models'
        reveal = route + '/reveal'
        body = dict(id='gpt-2',password=self.admin_password)
        for auth, code in ((None,401), (self.app,403)):
            self.assertEqual(self.http('GET',route,auth)[0], code)
            self.assertEqual(self.http('POST',reveal,auth,body)[0], code)
        for path in (route, reveal):
            self.assertEqual(self.http('GET',path,self.admin + '-invalid')[0],401)
        model_pool.failure('gpt-1','quota')
        status, headers, data = self.http('GET',route,self.admin)
        self.assertEqual((status, headers['Cache-Control']), (200, 'no-store'))
        self.assertNotIn('example-private-',json.dumps(data))
        self.assertEqual(data['keys'][1]['source'],'second')
        self.assertEqual(data['keys'][1]['status'],'active')
        self.assertEqual((data['active'],data['standby'],data['failed']),(1,2,1))
        self.assertEqual(data['events'][0]['kind'],'failure')
        self.assertEqual(self.http('GET',reveal,self.admin)[0],405)
        self.assertEqual(self.http('POST',reveal,self.admin,dict(body,password='bad'))[0],403)
        self.assertEqual(self.http('POST',reveal,self.admin,dict(body,id=str(self.files[0])))[0],404)
        status, headers, data = self.http('POST',reveal,self.admin,body)
        self.assertEqual((status,headers['Cache-Control'],data),(200,'no-store',{'key':self.files[1].read_text()}))

    def test_cooldown_dedup_and_recovery(self):
        self.files[2].write_text(self.files[0].read_text())
        def order():
            return [i for i,p,k in model_pool.candidates()]
        self.assertEqual(order(),['gpt-1','gpt-2','deepseek'])
        model_pool.failure('gpt-1','rate_limit')
        model_pool.failure('gpt-2','auth')
        model_pool.success('gpt-1')  # late completion from an overlapping request
        self.assertEqual(order(),['deepseek'])
        with patch('time.time',return_value=model_pool.time.time()+61):
            self.assertEqual(order(),['gpt-1','deepseek'])
            model_pool.success('gpt-1')
            data = model_pool.snapshot()
            self.assertEqual(data['events'][0]['kind'], 'recovery')
            self.assertEqual(data['keys'][0]['status'], 'active')
        self.files[3].unlink()
        self.assertEqual(model_pool.snapshot()['keys'][-1]['status'],'failed')
