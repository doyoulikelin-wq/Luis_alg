import contextlib
import io
import json
import os
from pathlib import Path
import threading
import tempfile
import unittest
from unittest.mock import patch

import materials
import storage


class MaterialStoreTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = base/'curated'
        self.root.mkdir()
        self.current = base/'current'
        self.current.symlink_to(self.root,target_is_directory=True)
        self.uploads = base/'incoming'
        stack.enter_context(patch.dict(os.environ,GUIGUI_MATERIAL_ROOT=str(self.current),
                                     GUIGUI_MATERIAL_UPLOAD_DIR=str(self.uploads)))
        stack.enter_context(patch.object(storage,'DB',base/'materials.sqlite'))
        self.con = stack.enter_context(contextlib.closing(storage.conn()))
        self.con.executescript(storage.SCHEMA)
        materials.initialize(self.con)
        with self.con:
            self.con.executemany('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)',
                                 [('a','甲','test'),('b','乙','test')])

    def add_file(self, name, data=b'file'):
        path = self.root/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes(data)
        return path

    def upload(self, name='校勘笔记.md', data='春风\n日柱'.encode(), **kwargs):
        return materials.upload(self.con,'a',name,io.BytesIO(data),len(data),**kwargs)

    def read(self, mid):
        meta, file = materials.open_material(self.con,mid)
        with file:
            return meta,file.read()

    def test_catalog_unicode_search_pages_missing_and_review_retention(self):
        path = self.add_file('史料/左传.MD','春秋'.encode())
        self.add_file('卷二/原文.txt')
        self.add_file('卷三/原文.txt')
        self.add_file('.ignored/secret.txt')
        self.add_file('史料/.index')
        (self.root/'directory-link').symlink_to(path.parent,target_is_directory=True)
        (self.root/'link.pdf').symlink_to(path)
        self.assertEqual(materials.index_archive(self.con)['indexed'],3)
        rows=materials.list_materials(self.con,'a',q='史料')['materials']
        self.assertEqual(len(rows),1)
        item=rows[0]
        self.assertEqual(item['size'],len('春秋'.encode()))
        self.assertEqual(item['format'],'md')
        self.assertEqual(item['date'],storage.stamp(path.stat().st_mtime))
        self.assertIsNone(item['source'])
        meta,data = self.read(item['id'])
        self.assertEqual(meta['name'],'左传.MD')
        self.assertEqual(data,'春秋'.encode())
        p1 = materials.list_materials(self.con,'a',q='原文',limit=1)
        p2 = materials.list_materials(self.con,'a',q='原文',limit=1,cursor=p1['next_cursor'])
        self.assertEqual(p1['total'],2)
        self.assertNotEqual(p1['materials'][0]['id'],p2['materials'][0]['id'])
        self.assertIsNone(p2['next_cursor'])
        materials.rate_material(self.con,'a',item['id'],5)
        self.assertEqual(materials.index_archive(self.con)['newly_missing'],0)
        path.unlink()
        self.assertEqual(materials.index_archive(self.con)['newly_missing'],1)
        with self.assertRaisesRegex(storage.Fault,'material_not_found'):
            materials.get_material(self.con,'a',item['id'])
        self.add_file('史料/左传.MD',b'revised')
        materials.index_archive(self.con)
        self.assertEqual(materials.get_material(self.con,'a',item['id'])['my_rating'],5)
        self.assertEqual(self.read(item['id'])[1],b'revised')

    def test_open_refuses_symlink_swap_for_each_level_and_changed_size(self):
        src=self.add_file('资料/注.txt',b'abcd')
        outside=self.root.parent/'outside'
        outside.mkdir()
        (outside/'注.txt').write_bytes(b'leak')
        materials.index_archive(self.con)
        mid=materials.list_materials(self.con,'a')['materials'][0]['id']
        src.unlink()
        src.symlink_to(outside/'注.txt')
        with self.assertRaisesRegex(storage.Fault,'material_unavailable'):
            materials.open_material(self.con,mid)
        src.unlink()
        src.parent.rmdir()
        src.parent.symlink_to(outside,target_is_directory=True)
        with self.assertRaisesRegex(storage.Fault,'material_unavailable'):
            materials.open_material(self.con,mid)
        src.parent.unlink()
        self.add_file('资料/注.txt',b'different length')
        with self.assertRaisesRegex(storage.Fault,'material_changed'):
            materials.open_material(self.con,mid)

    def test_release_titles_preserve_search_download_name_and_reviews(self):
        relative = '快照/edition-23.TXT'
        path = self.add_file(relative, '正文'.encode())
        book = self.root.parent/'titles.json'
        materials.index_archive(self.con)
        before = materials.list_materials(self.con,'a')['materials'][0]
        mid = before['id']
        comment = materials.add_comment(self.con,'a',mid,{'content':'核对段落。'})
        materials.rate_material(self.con,'a',mid,4)
        for title in ('食神（节录）', '论食神与取运（节录）'):
            book.write_text(json.dumps({relative:title},ensure_ascii=False),encoding='utf-8')
            self.assertEqual(materials.index_archive(self.con)['indexed'],1)
            for term in (title, 'EDITION-23', relative):
                result = materials.list_materials(self.con,'a',q=term)['materials']
                self.assertEqual(len(result),1)
                row = result[0]
                self.assertEqual((row['id'],row['name'],row['original_name'],row['relative_path']),
                                 (mid,title,'edition-23.TXT',relative))
                self.assertEqual((row['format'],row['date'],row['my_rating'],row['latest_comment']),
                                 ('txt',storage.stamp(path.stat().st_mtime),4,comment))
            opened, data = self.read(mid)
            self.assertEqual((opened['title'],opened['name'],data),(title,'edition-23.TXT','正文'.encode()))
        book.write_text('{"unknown.txt":"坏索引"}')
        with self.assertRaisesRegex(ValueError,'missing material'):
            materials.index_archive(self.con)
        self.assertEqual(materials.get_material(self.con,'a',mid)['name'],title)
        book.unlink()
        book.symlink_to(path)
        with self.assertRaises(OSError):
            materials.index_archive(self.con)
        book.unlink()
        materials.index_archive(self.con)
        self.assertEqual(materials.get_material(self.con,'a',mid)['name'],'edition-23.TXT')
        self.assertEqual(materials.list_materials(self.con,'b',q='节录')['total'],0)

    def test_uploads_provenance_untrusted_name_retries_and_shared_annotations(self):
        a=self.upload(client_id='stable')
        self.assertEqual(self.upload(client_id='stable')['id'],a['id'])
        duplicate=self.upload()
        self.assertNotEqual(duplicate['id'],a['id'])
        self.assertEqual(set(x.name for x in self.uploads.iterdir()),{a['id'],duplicate['id']})
        self.assertEqual(self.read(a['id'])[1],'春风\n日柱'.encode())
        self.assertEqual(a['source'],{'username':'甲','date':a['date']})
        mid=a['id']
        self.assertEqual(materials.rate_material(self.con,'a',mid,5)['rating_count'],1)
        materials.rate_material(self.con,'a',mid,3)
        ratings=materials.rate_material(self.con,'b',mid,5)
        self.assertEqual((ratings['my_rating'],ratings['rating_count'],ratings['rating_average']),(5,2,4))
        for stars in (True,0,6,3.4,'4'):
            with self.assertRaisesRegex(storage.Fault,'invalid_rating'):
                materials.rate_material(self.con,'a',mid,stars)
        one=materials.add_comment(self.con,'a',mid,{'content':'甲方核对。','client_id':'1'})
        self.assertEqual(one,materials.add_comment(self.con,'a',mid,{'content':'甲方核对。','client_id':'1'}))
        two=materials.add_comment(self.con,'b',mid,{'content':'乙的反馈。','client_id':'1'})
        first=materials.get_comments(self.con,'a',mid,limit=1)
        second=materials.get_comments(self.con,'a',mid,limit=1,cursor=first['next_cursor'])
        self.assertEqual([first['comments'][0],second['comments'][0]],[two,one])
        self.assertEqual(materials.get_material(self.con,'a',mid)['latest_comment'],two)
        self.assertEqual(materials.get_material(self.con,'a',mid)['comment_count'],2)
        with self.assertRaisesRegex(storage.Fault,'client_conflict'):
            materials.add_comment(self.con,'a',mid,{'content':'不同的内容','client_id':'1'})
        with self.assertRaisesRegex(storage.Fault,'client_conflict'):
            self.upload(data=b'changed',client_id='stable')
        for name in ('../abc','foo/bar','foo\\bar','\x00.bin','bad\n.txt','\u202e.txt'):
            with self.assertRaisesRegex(storage.Fault,'invalid_filename'):
                self.upload(name)
        self.assertEqual(self.upload('空.txt',b'')['size'],0)

    def test_upload_failure_no_partial_row_or_file_and_crash_recovery(self):
        with self.assertRaisesRegex(storage.Fault,'file_too_large'):
            materials.upload(self.con,'a','too.bin',io.BytesIO(b''),materials.MAX_UPLOAD_BYTES+1)
        with self.assertRaisesRegex(storage.Fault,'incomplete_upload'):
            materials.upload(self.con,'a','short.bin',io.BytesIO(b'abc'),4)
        def expired(con):
            raise storage.Fault(401,'session_expired','expired')
        with self.assertRaisesRegex(storage.Fault,'session_expired'):
            self.upload(check_access=expired)
        with patch.object(materials.shutil,'disk_usage') as usage:
            usage.return_value.free=0
            with self.assertRaisesRegex(storage.Fault,'insufficient_storage'):
                self.upload()
        self.assertEqual(materials.list_materials(self.con,'a')['total'],0)
        self.assertEqual(list(self.uploads.iterdir()),[])
        kept=self.upload()
        pending=str(materials.uuid.uuid4())
        (self.uploads/pending).write_bytes(b'in flight')
        with self.con:
            self.con.execute('INSERT INTO lab_material_upload_pending VALUES(?)',(pending,))
        self.assertEqual(materials.recover_uploads(self.con),1)
        self.assertEqual([p.name for p in self.uploads.iterdir()],[kept['id']])
        self.assertEqual(materials.recover_uploads(self.con),0)


    def test_concurrent_uploads_with_same_retry_key_publish_one_row(self):
        barrier = threading.Barrier(2)
        recorded = []
        errors = []
        class ConcurrentBody(io.BytesIO):
            def read(self, size):
                barrier.wait(5)
                return super().read(size)
        def worker():
            try:
                with contextlib.closing(storage.conn()) as con:
                    recorded.append(materials.upload(con,'a','同时提交.txt',ConcurrentBody(b'abc'),3,
                                                     client_id='parallel')['id'])
            except Exception as error:
                errors.append(error)
        workers=[threading.Thread(target=worker) for _ in range(2)]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join(8)
        self.assertFalse(errors)
        self.assertEqual(len(recorded),2)
        self.assertEqual(len(set(recorded)),1)
        self.assertEqual(materials.list_materials(self.con,'b')['total'],1)
        self.assertEqual([f.name for f in self.uploads.iterdir()],[recorded[0]])
        self.assertEqual(self.read(recorded[0])[1],b'abc')
