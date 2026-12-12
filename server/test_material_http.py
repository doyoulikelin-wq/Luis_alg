import contextlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from urllib.parse import quote
from unittest.mock import patch
import zipfile

import lab_api
import material_preview
import material_works
import materials
import server
import storage

BASE='/guiguillm/api'
ORIGIN='https://lab.example.test'


class MaterialHTTPTest(unittest.TestCase):
    def setUp(self):
        stack=self.enterContext(contextlib.ExitStack())
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        source=root/'originals'
        source.mkdir()
        self.article=source/'原始文献.txt'
        self.article.write_text('甲'*22000+'换页结束',encoding='utf-8')
        stack.enter_context(patch.dict('os.environ',GUIGUI_MATERIAL_ROOT=str(source),
                                     GUIGUI_MATERIAL_UPLOAD_DIR=str(root/'uploads')))
        stack.enter_context(patch.object(server,'ATTEMPTS',{}))
        stack.enter_context(patch.object(storage,'DB',root/'test.sqlite'))
        storage.initialize()
        with contextlib.closing(storage.conn()) as con:
            materials.index_archive(con)
        api=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        self.address=api.server_address
        stack.callback(api.server_close)
        threading.Thread(target=api.serve_forever,kwargs={'poll_interval':.01},daemon=True).start()
        stack.callback(api.shutdown)
        self.a,self.b=[self.register(name,digits) for name,digits in (('testwriter','71'),('reviewer','72'))]

    def request(self,method,path,*,data=None,headers=None,cookie=None):
        h={'Host':'lab.example.test','Origin':ORIGIN,**(headers or {})}
        if cookie:
            h['Cookie']=cookie
        if data is not None and not isinstance(data,bytes):
            data=json.dumps(data).encode()
            h['Content-Type']='application/json'
        with contextlib.closing(http.client.HTTPConnection(*self.address,timeout=8)) as c:
            c.request(method,BASE+path,data,h)
            r=c.getresponse()
            body=r.read()
            if body and r.headers.get_content_type()=='application/json':
                body=json.loads(body)
            return r.status,r.headers,body

    def ok(self,method,path,**kwargs):
        status,_,body=self.request(method,path,**kwargs)
        self.assertEqual(status,200,body)
        return body

    def register(self,name,digits):
        s,h,_=self.request('POST','/register',data={'username':name,'password':'only-for-this-test','phone':'+120255501'+digits})
        self.assertEqual(s,200)
        return SimpleCookie(h['Set-Cookie'])[lab_api.COOKIE].OutputString(attrs=[])

    def upload(self,name,data,**headers):
        return self.request('POST','/materials/upload',data=data,cookie=self.a,headers={
            'Content-Type':'application/octet-stream','X-Filename':quote(name,safe=''),**headers})

    def test_catalog_preview_pages_and_controlled_download(self):
        items=self.ok('GET','/materials',cookie=self.a)
        row=items['materials'][0]
        self.assertEqual((items['total'],row['name'],row['source']),(1,self.article.name,None))
        path='/materials/'+row['id']
        self.assertEqual(self.request('GET',path+'/preview')[0],401)
        self.assertEqual(self.request('GET',path+'/download')[0],401)
        first=self.ok('GET',path+'/preview',cookie=self.b)
        second=self.ok('GET',path+'/preview?offset='+str(first['next_offset']),cookie=self.b)
        self.assertEqual(first['text']+second['text'],self.article.read_text())
        status,headers,data=self.request('GET',path+'/download',cookie=self.b,headers={'Range':'bytes=3-8'})
        self.assertEqual((status,data),(206,self.article.read_bytes()[3:9]))
        self.assertIn('filename*=UTF-8',headers['Content-Disposition'])
        self.assertEqual(self.request('GET',path+'/download',cookie=self.b,headers={'Range':'bytes=80000-'})[0],416)
        self.assertEqual(self.request('GET',path+'/content',cookie=self.a)[0],415)

    def test_upload_rating_and_shared_comments(self):
        status,_,row=self.upload('同事的文章.html','<script>bad()</script><p>可查原文</p>'.encode(),**{'X-Client-Id':'7d227adf-2084-41c0-b70b-d020478516a9'})
        self.assertEqual(status,200,row)
        self.assertEqual(row['source'],{'username':'testwriter','date':row['date']})
        found=self.ok('GET','/materials?q='+quote('同事'),cookie=self.b)['materials']
        self.assertEqual([r['id'] for r in found],[row['id']])
        path='/materials/'+row['id']
        self.assertEqual(self.ok('GET',path+'/preview',cookie=self.b)['text'],'可查原文')
        self.assertEqual(self.request('GET',path+'/content',cookie=self.b)[0],415)
        self.ok('PUT',path+'/rating',cookie=self.a,data={'stars':5})
        self.ok('PUT',path+'/rating',cookie=self.b,data={'stars':3})
        self.assertEqual(self.ok('PUT',path+'/rating',cookie=self.a,data={'stars':1})['rating_average'],2)
        self.assertEqual(self.request('PUT',path+'/rating',cookie=self.b,data={'stars':4},headers={'Origin':'https://other.test'})[0],403)
        self.assertEqual(self.request('PUT',path+'/rating',cookie=self.b,data={'stars':6})[0],422)
        for cookie,content in ((self.a,'第一份评注'),(self.b,'另一人的评注')):
            comment=self.ok('POST',path+'/comments',cookie=cookie,data={'content':content,'client_id':'test1'})
            self.assertTrue(comment['created_at'].endswith('Z'))
        for reader in (self.a,self.b):
            listed=self.ok('GET',path+'/comments',cookie=reader)
            self.assertEqual({(r['username'],r['content']) for r in listed['comments']},
                             {('testwriter','第一份评注'),('reviewer','另一人的评注')})
        self.assertEqual(self.upload('../other.txt',b'hello')[0],422)

    def test_existing_book_formats(self):
        with io.BytesIO() as doc:
            with zipfile.ZipFile(doc,'w') as z:
                z.writestr('word/document.xml','<d xmlns="urn:word"><p><r><t>测试正文</t></r></p></d>')
            status,_,row=self.upload('参考文献.docx',doc.getvalue())
        self.assertEqual(status,200)
        self.assertEqual(self.ok('GET','/materials/'+row['id']+'/preview',cookie=self.b)['text'],'测试正文')
        raw='测试中文'.encode('gb18030')
        self.assertEqual(material_preview.text_part(io.BytesIO(raw),0,len(raw),material_preview.text_encoding(raw))['text'],'测试中文')
        status,_,row=self.upload('损坏的电子书.epub',b'broken')
        self.assertEqual(self.request('GET','/materials/'+row['id']+'/preview',cookie=self.b)[0],422)

    def test_commented_works_and_uploads_are_pinned_before_pagination(self):
        def item(name):
            return {'path':name, 'label':name, 'coverage':'full'}

        source = self.article.parent
        for name in ('甲.txt','乙.txt','丙.txt'):
            (source/name).write_text('正文', encoding='utf-8')
        atlas = {'works':[
            {'id':'essay','kind':'article','title':'首篇','coverage':'full',
             'editions':[{'title':'网页版','items':[item(self.article.name)]}]},
            {'id':'book','kind':'book','title':'原书','coverage':'full','editions':[
                {'title':'版本一','items':[item('甲.txt')]},
                {'title':'版本二','items':[item('乙.txt'),item('丙.txt')]}]}]}
        catalog = source.parent/'works.json'
        catalog.write_text(json.dumps(atlas), encoding='utf-8')
        self.enterContext(patch.object(material_works,'CATALOGUE',catalog))
        with contextlib.closing(storage.conn()) as db, db:
            materials.index_archive(db)
            db.execute("UPDATE identity_accounts SET role='admin' WHERE username_key='reviewer'")
        _,_,upload = self.upload('合订补充.txt', b'notes')
        _,_,other = self.upload('合订附录.txt', b'extras')
        ids = {r['name']:r['id'] for r in self.ok('GET','/materials',cookie=self.a)['materials']}
        self.ok('PUT','/materials/'+ids[self.article.name]+'/rating',cookie=self.a,data={'stars':5})
        for mid in (ids['甲.txt'],ids['丙.txt'],upload['id']):
            self.ok('POST','/materials/'+mid+'/comments',cookie=self.a,data={'content':'新评注'})
        for reader in (self.a,self.b):
            seen = []
            cursor = None
            while True:
                suffix = '&cursor='+cursor if cursor else ''
                data = self.ok('GET','/materials/works?limit=1'+suffix,cookie=reader)
                work, = data['works']
                seen.append((work['id'],work['comment_count']))
                cursor = data['next_cursor']
                if not cursor:
                    break
                self.assertLess(len(seen),4)
            self.assertEqual(seen,[('file-'+upload['id'],1),('book',2),('essay',0),('file-'+other['id'],0)])
            filtered = self.ok('GET','/materials/works?kind=unassigned&q='+quote('合订'),cookie=reader)
            self.assertEqual([w['comment_count'] for w in filtered['works']],[1,0])
            detail = self.ok('GET','/materials/works/book',cookie=reader)
            self.assertEqual(detail['comment_count'],2)
            edition = detail['editions'][0]
            self.assertEqual((edition['title'],edition['comment_count']),('版本二',1))
            self.assertEqual([i['label'] for i in edition['items']],['丙.txt','乙.txt'])
        self.ok('POST','/materials/'+ids['甲.txt']+'/comments',cookie=self.b,data={'content':'再评注'})
        first = self.ok('GET','/materials/works?limit=1',cookie=self.a)['works'][0]
        self.assertEqual((first['id'],first['comment_count']),('book',3))

    def test_work_catalogue_and_persistent_reviews(self):
        source = self.article.parent
        (source/'章节.txt').write_text('另一份正文')
        atlas = {'works':[{'id':'book1','kind':'book','title':'原书','coverage':'full',
                  'note':'核过首尾卷','editions':[
                      {'title':'影印','items':[{'path':self.article.name,'label':'原书影印版',
                                           'coverage':'full','note':'核过目录和终卷'}]},
                      {'title':'乙本','items':[{'path':'章节.txt','label':'第三章',
                                           'coverage':'partial','note':'取自此章第九页'}]}]},
                  {'id':'essay1','kind':'article','title':'附录署名短评','coverage':'partial',
                   'editions':[{'title':'附录','items':[{'path':'章节.txt','label':'短评节录',
                                          'coverage':'partial','note':'与原书同一文件'}]}]}]}
        catalog = source.parent/'works.json'
        catalog.write_text(json.dumps(atlas),encoding='utf-8')
        self.enterContext(patch.object(material_works,'CATALOGUE',catalog))
        with contextlib.closing(storage.conn()) as db:
            materials.index_archive(db)
        mid = self.ok('GET','/materials?q='+quote(self.article.name),cookie=self.a)['materials'][0]['id']
        self.ok('PUT','/materials/'+mid+'/rating',cookie=self.a,data={'stars':4})
        self.ok('POST','/materials/'+mid+'/comments',cookie=self.a,data={'content':'已在原资料评注'})
        _,_,upload = self.upload('用户补充.txt',b'new separate file')
        self.assertEqual(self.request('GET','/materials/works')[0],401)
        self.assertEqual(self.request('GET','/materials/works/book1')[0],401)
        page = self.ok('GET','/materials/works?limit=1',cookie=self.b)
        self.assertEqual(page['totals'],{'book':1,'article':1,'other':0,'unassigned':1,'materials':3})
        self.assertEqual(page['coverage_totals']['book'],{'full':1,'partial':0,'unverified':0})
        self.assertEqual(page['total'],3)
        self.assertEqual((page['works'][0]['edition_count'],page['works'][0]['material_count']),(2,2))
        second = self.ok('GET','/materials/works?limit=1&cursor='+page['next_cursor'],cookie=self.b)
        third = self.ok('GET','/materials/works?limit=1&cursor='+second['next_cursor'],cookie=self.b)
        self.assertEqual([r['works'][0]['id'] for r in (page,second,third)],
                         ['book1','essay1','file-'+upload['id']])
        self.assertIsNone(third['next_cursor'])
        filtered = self.ok('GET','/materials/works?q='+quote('第三章')+'&kind=book&coverage=full',cookie=self.b)
        self.assertEqual((filtered['total'],filtered['works'][0]['id']),(1,'book1'))
        edition = self.ok('GET','/materials/works/book1',cookie=self.a)['editions'][0]
        original = edition['items'][0]['material']
        self.assertEqual(original['id'],mid)
        self.assertEqual((original['my_rating'],original['latest_comment']['content']),(4,'已在原资料评注'))
        same = self.ok('GET','/materials/works/book1',cookie=self.b)['editions'][0]['items'][0]['material']
        self.assertIsNone(same['my_rating'])
        self.assertEqual(same['comment_count'],1)
        up = self.ok('GET','/materials/works/file-'+upload['id'],cookie=self.b)
        self.assertEqual(up['editions'][0]['items'][0]['material']['source']['username'],'testwriter')
        self.assertEqual(self.request('GET','/materials/works/file-'+mid,cookie=self.a)[0],404)
        self.assertEqual(self.request('GET','/materials/works?coverage=invalid',cookie=self.a)[0],422)
        self.assertEqual(self.request('GET','/materials/works?cursor=invalid',cookie=self.a)[0],422)
        self.assertEqual(self.request('POST','/materials/works/book1',data={},cookie=self.a)[0],405)
        self.article.unlink()
        with contextlib.closing(storage.conn()) as db:
            materials.index_archive(db)
        changed = self.ok('GET','/materials/works/book1',cookie=self.a)
        self.assertEqual((changed['coverage'],changed['edition_count']),('unverified',1))


if __name__=='__main__':
    unittest.main()
