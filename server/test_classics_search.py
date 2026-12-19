"""Synthetic fixtures exercise source and ranking boundaries without shipping private books."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import classics_search as search


class TestClassicsSearch(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.output = self.base / 'private.sqlite3'
        self.seed = self.base / 'seed.json'
        self.universal = self.base / 'universal.json'
        self.universal.write_text(json.dumps({'cells': {}}))
        self.seed.write_text(json.dumps({'sources': [
            {'source_id':'book1', 'title':'子平真诠','source_kind':'classical_primary_body'},
            {'source_id':'book2', 'title':'三命通會','source_kind':'classical_commentary'},
            {'source_id':'other', 'title':'工程规则','source_kind':'engineering_implementation'}],
            'passages':[self.record('one','book1','论用神','测试月令格局示例甲'),
                        self.record('two','book2','卷二','月令测试说明示例乙', 'classical_commentary'),
                        self.record('three','other','内部','工程规则不是原书')],
            'rule_passages':[{'passage_id':i,'support_kind':'method_basis'} for i in ('one','two','three')]}))
        self.env = patch.dict(os.environ, GUIGUI_CLASSICS_DB=str(self.output))
        self.env.start()
        self.addCleanup(self.env.stop)

    @staticmethod
    def record(pid, source, chapter, quote, kind='classical_primary_body'):
        return dict(passage_id=pid, source_id=source, section=chapter, quote=quote,
                    quote_sha256=search.digest(quote), support_scope='现代整理的解释',
                    source_kind=kind, verification_status='exact_pinned_pdf_excerpt_visually_verified')

    def test_compare_cite_two_real_books_and_never_fill_an_unknown_one(self):
        search.build_database(self.seed,self.universal,self.output)
        hits = search.retrieve('比较《子平真诠》和《三命通会》怎么解释月令')
        self.assertEqual(set(hits), {'one','two'})
        self.assertEqual(hits['two']['source_kind'], 'classical_commentary')
        self.assertEqual(hits['one']['quote'], '测试月令格局示例甲')
        self.assertEqual(hits['one']['scope'], '现代整理的解释')
        self.assertEqual(set(search.retrieve('《子平真诠》和《未知书籍》谈月令')), {'one'})
        self.assertEqual(search.retrieve('《未知书籍》谈月令'), {})
        self.assertEqual(search.retrieve('量子纠缠', preferred_ids=['one']), {})
        self.assertEqual(set(search.retrieve('那再解释一下', terms=['月令'])), {'one','two'})
        self.assertEqual(set(search.retrieve('《子平真诠》《论用神》讲月令')), {'one'})

    def test_explicit_book_chapter_and_cross_book_season_comparison(self):
        universal = self.record('winter','s','三冬戊土','测试冬月戊土的格位用神条件')
        universal.update(title='穷通宝鉴',verification_status='archived_source_and_excerpt_hash_verified')
        self.universal.write_text(json.dumps({'cells':{'戊子':{'classical_citations':[universal],'source_context':[]}}}))
        search.build_database(self.seed,self.universal,self.output)
        question='《子平真诠》与《穷通宝鉴》看冬月戊土，是否在讲同一种用神？请各举一句书上确有的话。'
        books = {r['book'] for r in search.retrieve(question,terms=['用神','戊日子月','月令']).values()}
        self.assertEqual(books,{'子平真诠','穷通宝鉴'})
        self.assertEqual(search.retrieve('《子平真诠·论官杀混杂》谈月令吗'),{})
        self.assertEqual(set(search.retrieve('《子平真诠·论用神》谈月令吗')),{'one'})

    def test_exact_verification_requires_entire_source_phrase_and_returns_original(self):
        self.assertFalse(search.database_available())
        seed = json.loads(self.seed.read_text())
        # Synthetic text exercises the same space/punctuation/traditional script boundaries.
        original = '章句測試，專求月令。'
        seed['passages'][0].update(quote=original,quote_sha256=search.digest(original))
        self.seed.write_text(json.dumps(seed))
        search.build_database(self.seed,self.universal,self.output)
        self.assertTrue(search.database_available())
        question='真是《子平真诠·论用神》的原文吗？'
        self.assertEqual(search.exact_matches('測試专求 月令',question)['one']['quote'],'測試，專求月令')
        self.assertEqual(search.exact_matches('專求月令，缺什么就补什么',question),{})
        self.assertEqual(search.exact_matches('專求月令','《未知书籍》原文？'),{})
        self.assertEqual(search.exact_matches('專求月令','《子平真诠·另一章》原文？'),{})
        self.assertEqual(search.exact_matches('现代整理的解释',question),{})

    def test_separate_numbered_transcription_records(self):
        sample = '录文说明不入库存。\nZ21-P01｜网页L48\n独立的段落在这里。\n\nL115｜篇题/表头/引语标识\n论五行\nL116｜U013S02-P116\n明确的测试原文。\nL48｜随后一条的正文。'
        self.assertEqual(list(search.numbered_lines(sample.encode())),[
            ('48','独立的段落在这里。'),('115','论五行'),('116','明确的测试原文。'),('48','随后一条的正文。')])

    def test_corrupt_source_rejected_and_existing_index_preserved(self):
        search.build_database(self.seed,self.universal,self.output)
        seed = json.loads(self.seed.read_text())
        seed['passages'][0]['quote'] += ' 篡改'
        self.seed.write_text(json.dumps(seed))
        with self.assertRaises(ValueError):
            search.build_database(self.seed,self.universal,self.output)
        self.assertIn('one', search.retrieve('月令'))
        with closing(sqlite3.connect(self.output)) as con, con:
            con.execute("UPDATE passages SET quote=? WHERE id='one'",('静默修改',))
        self.assertNotIn('one', search.retrieve('月令'))

    def test_transcriptions_pin_sources_and_do_not_attribute_annotations_or_later_titles(self):
        (self.base/'02_AI可读原文').mkdir()
        folder = self.base/'04_既有研究成果/sources/texts'
        folder.mkdir(parents=True)
        books = {'name':'三命通会_四库工作本_提要及十二卷','sources':[]}
        for vol, heading in [('卷02', '十干分配天文'), ('卷05','飛天禄馬')]:
            raw = ('L1｜論測試\nL2｜甲段正文用于测试明确篇名之后第一段\n'
                   f'L3｜{heading}\nL4｜乙段正文用于测试只显示本卷的后来篇章\n'
                   'L5｜〈此处的夹注不能算作正文内容〉\n'
                   'L6｜真正原文示例保留足够长度供核查〖校：这是编者补注〗夹注后的独立原文仍然可独立核查\n')
            name = vol+'.txt'
            (folder/name).write_text(raw, encoding='utf-8')
            books['sources'].append(dict(title=vol,sourcePath='sources/texts/'+name,sha256=search.digest(raw)))
        (self.base/'02_AI可读原文/三书汇编来源清单.json').write_text(json.dumps({'books':[books]}))
        rows = [r for _,r,_ in search.corpus_rows(self.base)]
        self.assertEqual({r['chapter'] for r in rows if r['quote'].startswith('乙段')}, {'卷二','卷五'})
        self.assertEqual({r['chapter'] for r in rows if r['quote'].startswith('甲段')}, {'卷二·論測試','卷五·論測試'})
        self.assertFalse(any('编者' in r['quote'] or '不能算' in r['quote'] or ('真正原文' in r['quote'] and '夹注后' in r['quote']) for r in rows))
        (folder/'卷02.txt').write_text('换版')
        with self.assertRaises(ValueError):
            list(search.corpus_rows(self.base))

    def test_unlabelled_or_unverified_excerpt_and_missing_database(self):
        row = dict(self.record('one','s','第 5 页','原文'), title='子平真诠')
        self.assertIsNone(search.verified_excerpt(row))
        self.assertIsNone(search.verified_excerpt(dict(row,section='论用神',verification_status='unverified')))
        self.assertEqual(search.retrieve('月令'), {})
        self.assertFalse(self.output.exists())

    def test_explicit_months_bind_to_their_own_passages_in_one_chapter(self):
        test_cells = {}
        for cell,quote in [('戊亥','十月的示例节录甲。'),('戊子','十一月的示例节录乙。')]:
            row = self.record(cell,'s','三冬戊土',quote)
            row.update(title='穷通宝鉴',verification_status='archived_source_and_excerpt_hash_verified')
            test_cells[cell] = {'classical_citations':[row],'source_context':[]}
        self.universal.write_text(json.dumps({'cells':test_cells}))
        search.build_database(self.seed,self.universal,self.output)
        for month in ('子月','十一月','仲冬','冬月'):
            hits = search.retrieve('《穷通宝鉴》里'+month+'戊土如何取用？')
            self.assertEqual([v['quote'] for v in hits.values()],['十一月的示例节录乙。'])
        hits = search.retrieve('《穷通宝鉴》说戊土十月与子月的不同条件是什么？')
        self.assertEqual({v['quote'] for v in hits.values()},{'十一月的示例节录乙。','十月的示例节录甲。'})
        self.assertEqual(search.month_cells('公历十一月的戊土'),[])

    def test_personal_reading_excludes_other_prescriptions_unless_specifically_compared(self):
        cells = {}
        for cell, chapter,quote in [('戊亥','三冬戊土','本章其他月的调候示例。'),('戊子','三冬戊土','本人月令的调候示例。'),
                                     ('乙子','三冬乙木','不同日主的调候示例。')]:
            item = self.record(cell,'s',chapter,quote)
            item.update(title='穷通宝鉴',verification_status='archived_source_and_excerpt_hash_verified')
            cells[cell] = {'classical_citations':[item],'source_context':[]}
        self.universal.write_text(json.dumps({'cells':cells}))
        search.build_database(self.seed,self.universal,self.output)
        chart = {'day':'戊午','month':'丙子'}
        for q in ('如何解读我的八字？','我的调候要用乙木吗？','比较甲木和乙木对我调候的作用？'):
            results = search.retrieve(q,terms=['调候','乙木'],birth_pillars=chart)
            self.assertEqual({v['quote'] for v in results.values()},{'本人月令的调候示例。'})
        self.assertEqual(search.exact_matches('不同日主的调候示例','我的调候有此依据吗？',birth_pillars=chart),{})
        comparison = search.retrieve('比较我的戊土日主和乙木日主的调候',birth_pillars=chart)
        self.assertEqual({v['chapter'] for v in comparison.values()},{'三冬乙木','三冬戊土'})
        self.assertNotIn('本章其他月的调候示例。',[v['quote'] for v in comparison.values()])

    def test_season_belongs_to_subject_not_proposed_remedy(self):
        for question,expected in [('辛金生在夏天就一定喜己土吗','三夏辛金'),
                                  ('冬天的戊土为什么也要看甲木和丙火','三冬戊土'),
                                  ('比较春季和秋季的甲木','')]:
            self.assertEqual(search.seasonal_subject(question),expected)

    def test_matched_sentence_window_stays_verbatim_and_complete(self):
        text = '例句甲。'*18 + '其中关于月令的完整例句。' + '例句乙。'*18
        quote = search.quote_window(text,['月令'],limit=36)
        self.assertIn(quote,text)
        self.assertTrue(quote.startswith('其中关于月令'))
        self.assertTrue(quote.endswith('。'))


if __name__=='__main__':
    unittest.main()
