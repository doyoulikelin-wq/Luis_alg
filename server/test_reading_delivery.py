"""App writer, SSE, history and idempotency checks using only local fixtures."""
import http.client
import json
import threading
import unittest
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

import advisory
import dao_compute
import server
import storage
import streaming
import test_model_failover as loop
import turn_router
from test_professional_detail import DETAIL, PERSONAL, QUESTION
from test_streaming import packet, wire_event


FIRST, REST = DETAIL.split('\n\n', 1)
NEXT, END = REST.split('。', 1)
START = FIRST + '\n\n' + NEXT + '。'
VIEW = {'version': 1, 'layout_kind': 'focused_reading', 'summary': FIRST, 'body': DETAIL}


class PairOpeningTests(unittest.TestCase):
    def test_checked_direction_or_limits_only_when_asked(self):
        pair = dict(people=[dict(pillars='壬子 癸卯 甲寅 丙寅'.split()),
                            dict(pillars='甲戌 庚午 戊午 戊午'.split())],
                    directions=[dict(source='甲方', receiver='乙方', day_role='七杀'),
                                dict(source='乙方', receiver='甲方', day_role='偏财')])
        complete = dao_compute.day_comparison(pair)
        pair['people'][1]['pillars'].pop()
        one_missing = dao_compute.day_comparison(dict(pair, missing_hours=['乙方'],
                                                      zi_mode='split-zi', samples=13))
        pair['people'][0]['pillars'].pop()
        partial = dao_compute.day_comparison(dict(pair, missing_hours=['甲方', '乙方'],
                                                  zi_mode='split-zi', samples=169))
        limits = '时辰不详，能核对已知三柱，但不能确定补上时柱后会多出哪些合冲。'
        advice = '合作先谈清楚谁负责交付，谁来验收。'
        cases = [
            ('偏财和七杀分别是哪个方向？', complete, complete),
            ('这两张图的日干互相怎么看？', complete, complete),
            ('合盘哪些能确认，哪些不能确定？', partial, complete + '两人' + limits),
            ('现在可以确定什么？', one_missing, complete + '乙方' + limits),
            ('日干互相怎么看，缺时还不能判断什么？', partial, complete + '两人' + limits),
            ('总共有几种时柱组合？', partial, partial),
            ('哪些能确认？时柱组合有多少？', one_missing, one_missing),
            ('哪些能确定？', complete, advice),
            ('时辰不知道，合作要注意什么？', partial, advice),
            ('合作前哪些事项要确认？', one_missing, advice),
            ('别说十神方向了，合作怎么分工？', complete, advice),
            ('七杀和偏财一起做事，如何分工？', complete, advice),
        ]
        with patch('advisory.model_json', side_effect=AssertionError('unexpected summary')):
            for question, checked, expected in cases:
                with self.subTest(question=question):
                    detail = checked + '\n\n' + advice + '\n\n' + DETAIL
                    visible = []
                    delivery = turn_router.ReadingDelivery(visible.append, single_pass=True)
                    receive = delivery.begin(pair=True)
                    receive(checked + '\n\n')
                    receive(detail[len(checked) + 2:])
                    self.assertEqual(delivery.finish(question, detail), (expected, detail))
                    self.assertFalse(visible)


class ReadingDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.app = loop.AppTakeoverTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.app.personal()

    def get(self, path):
        with closing(http.client.HTTPConnection(self.app.api, timeout=4)) as client:
            client.request('GET', server.PREFIX + path, headers={'Authorization': 'Bearer test'})
            return json.load(client.getresponse())['messages']

    def first_delta(self, response):
        while True:
            event, data = wire_event(response)
            if event == 'delta':
                self.assertEqual(data, {'text': FIRST, 'answer_mode': 'tianji'})
                return
            self.assertIn(event, ('start', 'progress'))

    def test_first_checked_paragraph_precedes_end_and_replays_without_rebuilding(self):
        app = self.app
        release = threading.Event()

        def writer(handler):
            handler.wfile.write(packet(START).encode())
            if release.wait(3):
                handler.wfile.write(loop.text(END).encode())

        app.replies = [loop.body(PERSONAL), writer]
        with patch('dialogue_view.build', return_value=VIEW) as build:
            response = app.request(QUESTION)
            try:
                self.first_delta(response)
                self.assertEqual(len(storage.turn_messages(app.db, app.cid)), 1)
                self.assertEqual(app.request(QUESTION, stream=False)['error']['code'], 'conversation_busy')
            finally:
                release.set()
            event, result = wire_event(response)
            self.assertEqual(event, 'done')
            self.assertTrue(build.call_args.kwargs['profile'])
            answer = app.request(QUESTION, stream=False)['message']
            self.assertEqual(result['message'], answer)
            self.assertEqual((answer['content'], answer['detail'], answer['tianji_view']), (FIRST, DETAIL, VIEW))
            self.assertEqual(self.get('/conversations/' + app.cid + '/messages')[-1], answer)
            found = self.get('/memory/search?q=' + quote('开票'))
            self.assertEqual(found, [answer | {'conversation_id': app.cid}])
            build.assert_called_once()
        app.expect('/gpt', '/gpt')
        with app.db as db:
            db.execute('DELETE FROM conversations WHERE id=?', (app.cid,))
            self.assertEqual(db.execute('SELECT count(*) FROM answer_views').fetchone()[0], 0)

    def test_json_and_short_two_paragraph_stream(self):
        app = self.app
        app.replies = [loop.body(PERSONAL), loop.body({'answer': DETAIL, 'source_ids': []}),
                       loop.body(PERSONAL), loop.text(START)]
        answer = app.request(QUESTION, stream=False)['message']
        self.assertEqual((answer['content'], answer['detail']), (FIRST, DETAIL))
        text, data = app.finish(app.request(QUESTION, client='two'))
        self.assertEqual(text, START)
        self.assertNotIn('detail', data['message'])
        app.expect('/gpt', '/gpt', '/gpt', '/gpt')

    def test_verbatim_brief_and_copy_source_match_in_json_and_stream(self):
        first = '先核对验收日期；2月初再确认回款; B组负责复核。'
        detail = first + '\n\n' + REST
        self.app.replies = [
            loop.body(PERSONAL), loop.body({'answer': detail, 'source_ids': []}),
            loop.body(PERSONAL), packet(first[:9]) + loop.text(detail[9:])]
        saved = self.app.request(QUESTION, stream=False)['message']
        visible, done = self.app.finish(self.app.request(QUESTION, client='two'))
        self.assertEqual(visible, first)
        for message in (saved, done['message']):
            self.assertEqual((message['content'], message['detail']), (first, detail))
            self.assertEqual(message['tianji_view'], dict(VIEW, summary=first, body=detail))
        self.app.expect('/gpt', '/gpt', '/gpt', '/gpt')

    def test_sent_brief_must_still_be_the_exact_standalone_opening(self):
        first = '先把范围谈妥；3月再签。'
        visible = []
        delivery = turn_router.ReadingDelivery(visible.append, single_pass=True)
        receive = delivery.begin()
        receive(first + '\n\n' + NEXT + '。')
        self.assertEqual(visible, [first])
        for changed in (first.replace('；', '。') + '\n\n' + REST,
                        first + '\n\n但如果对方改了条款，就先别签。' + REST):
            with self.subTest(changed=changed), self.assertRaises(storage.Fault):
                delivery.finish(QUESTION, changed)
        self.assertEqual(visible, [first])

    def test_caveat_in_following_sentence_stays_with_verdict(self):
        verdict, condition = '可以接这个项目。', '但如果合同里没写回款时间，就先缓一缓。'
        detail = '\n\n'.join((verdict, condition, DETAIL))
        self.app.replies = [loop.body(PERSONAL), packet(verdict + '\n\n但') + loop.text(detail[len(verdict)+3:])]
        text, data = self.app.finish(self.app.request(QUESTION))
        self.assertEqual((text, data['message']['detail']), (verdict + condition, detail))
        self.app.expect('/gpt', '/gpt')

    def test_long_attached_condition_is_not_rewritten_or_dropped(self):
        verdict = '可以接这个项目；3月再排期。'
        condition = ('但如果对方没有把需求范围、付款节点、交付日期、质量验收、验收负责人、逾期责任'
                     '和双方提出变更时应当采用的书面确认流程都写进合同，同时约定延期付款时由谁承担'
                     '已经产生的成本，就先不要接这个项目。')
        detail = verdict + '\n\n' + condition + '\n\n' + REST
        self.app.replies = [loop.body(PERSONAL), loop.text(detail)]
        text, data = self.app.finish(self.app.request(QUESTION))
        self.assertEqual(text, '这段判断的条件不能省，请点「详细推演」看原文。')
        self.assertEqual(data['message']['detail'], detail)
        self.assertNotIn('summary', data['message']['tianji_view'])
        self.app.expect('/gpt', '/gpt')

    def test_detail_invitations_are_not_answers(self):
        for invite in ('请点击查看详细分析。', '查看详细。', '具体分析请展开详情查看。', '请打开「详细推演」。'):
            for flags in ({}, {'local': True}, {'pair': True}):
                with self.subTest(invite=invite, flags=flags):
                    shown = []
                    delivery = turn_router.ReadingDelivery(shown.append, single_pass=True)
                    receive = delivery.begin(**flags)
                    prefix = '核对双方日主。\n\n' if flags.get('pair') else ''
                    receive(prefix + invite + '\n\n')
                    receive(START)
                    self.assertEqual(shown, [])
                    receive(END)
                    self.assertEqual(delivery.finish(QUESTION, prefix + invite + '\n\n' + DETAIL),
                                     (FIRST, prefix + DETAIL))
        self.assertEqual(turn_router.local_display('请查看详细的合同条款。')[0], '请查看详细的合同条款。')
        with self.assertRaises(storage.Fault):
            turn_router.local_display('请点击查看详细分析。')

    def test_citation_header_and_rejected_quote_never_reach_the_opening(self):
        visible = []
        delivery = turn_router.ReadingDelivery(visible.append, single_pass=True)
        quote = '孰能浊以静之徐清'
        sources = {'dao15': dict(book='道德经', chapter='第十五章', quote=quote)}

        def writer(system, payload, purpose, receive):
            receive('["dao')
            receive('15"]\n《道德经》说：“一定会发财”。\n\n' + FIRST)
            self.assertEqual(visible, [])
            receive('\n\n' + NEXT + '。')
            self.assertEqual(visible, [FIRST])
            receive(END + '《道德经》说：“' + quote + '”。')

        with patch('streaming.model_text', side_effect=writer):
            text, refs = advisory.compose(dict(question=QUESTION, route='personal'), sources, delivery.begin())
        short, detail = delivery.finish(QUESTION, text)
        self.assertEqual((short, visible), (FIRST, [FIRST]))
        self.assertNotIn('发财', detail)
        self.assertIn(quote, detail)
        self.assertEqual(refs, [{'book':'道德经', 'chapter':'第十五章'}])

    def test_unseen_primary_draft_does_not_prefix_backup(self):
        app = self.app
        app.replies = [loop.body(PERSONAL), packet('主请求的草稿。'), loop.text(DETAIL)]
        text, data = app.finish(app.request(QUESTION))
        self.assertEqual((text, data['message']['detail']), (FIRST, DETAIL))
        app.expect('/gpt', '/gpt', '/ds')

    def test_truncation_after_opening_neither_switches_nor_commits(self):
        app = self.app
        app.replies = [loop.body(PERSONAL), packet(START), loop.body(PERSONAL), loop.text(DETAIL)]
        text, _ = app.finish(app.request(QUESTION), error='model_stream_incomplete')
        self.assertEqual(text, FIRST)
        self.assertEqual(len(storage.turn_messages(app.db, app.cid)), 1)
        text, saved = app.finish(app.request(QUESTION))
        self.assertEqual((text, saved['message']['detail']), (FIRST, DETAIL))
        self.assertEqual(len(storage.turn_messages(app.db, app.cid)), 2)
        app.expect('/gpt', '/gpt', '/gpt', '/gpt')

    def test_cancel_after_first_paragraph_releases_upstream(self):
        app = self.app
        app.replies = [loop.body(PERSONAL), app.stall(packet(START))]
        self.first_delta(app.request(QUESTION))
        self.assertTrue(app.request(cancel=True)['cancelled'])
        self.assertTrue(app.stopped.wait(1))
        self.assertEqual(len(storage.turn_messages(app.db, app.cid)), 1)
        app.expect('/gpt', '/gpt')

    def test_pair_review_runs_before_any_display(self):
        def writer(*args, on_reading, **kwargs):
            send = on_reading(pair=True)
            send('两人日主互看。\n\n')
            send(START)
            send('甲对乙为七十分。')
            return '两人日主互看。\n\n' + START + '甲对乙为七十分。', []

        with patch('advisory.answer', side_effect=writer):
            text, data = self.app.finish(self.app.request(QUESTION))
        self.assertEqual(text, '两人日主互看。\n\n' + START)
        self.assertNotIn('detail', data['message'])

    def test_pair_review_preserves_advice_and_non_ratings(self):
        ordinary = ('甲方和乙方约十点三十分见面，花十分钟商量分工。'
                    '三分靠说，七分靠听。一分心就容易打断对方。这事得分两步。'
                    '不用纠结分数和权重。以上只核对本命原局，未看流盘，也不作吉凶评分。')
        self.assertEqual(turn_router.review_pair(ordinary), ordinary)
        for claim in ('合盘总分为82。', '甲对乙七十分，乙对甲八十五分。', '甲方占75%，乙方占25%。',
                      '甲对乙偏高，乙对甲偏低。', '两个方向加权平均。'):
            with self.subTest(claim=claim):
                self.assertEqual(turn_router.review_pair('别急。' + claim + ordinary), '别急。' + ordinary)

    def test_display_scope_follows_actual_writer_and_not_account_alone(self):
        app = self.app
        # The same words can be part of a translation, another person's
        # reading or a request for a story. Supply each known routing result.
        cases = [(turn_router.Route('chat', translation='一直译成英文'), {}, False),
                 (turn_router.Route('chat', ordinary=True), {}, False),
                 (turn_router.Route('chat'), {'text_task': True}, False),
                 (turn_router.Route('chat'), {'route':'personal', 'pair_reading':{'people':[]}}, True),
                 (turn_router.Route('chat'), {'route':'chat'}, True)]
        for i, (route, facts, allow_view) in enumerate(cases):
            def write(route, question, profile, body, options):
                streaming.chat_request('', {'question': question, 'saved_profile':profile, **facts}, 'answer')
                options['on_mode']('renli' if facts.get('route') == 'chat' else 'tianji')
                return route, FIRST, [], None
            with self.subTest(i=i), patch('turn_router.select', return_value=route), \
                 patch('turn_router.generate', side_effect=write), patch('dialogue_view.build', return_value=None) as build:
                record = app.request('能讲个典故吗？', client=str(i), stream=False)['message']
                self.assertNotIn('tianji_view', record)
                self.assertEqual(build.called, allow_view)
                if allow_view:
                    self.assertIsNone(build.call_args.kwargs['profile'])

    def test_only_confirmed_image_chart_can_build_view_and_never_with_account(self):
        app = self.app
        chart = {'charts':[{'index':1,'pillars':['庚辰', '壬午', '戊申', None]}], 'selected':1}
        for i, selection in enumerate((None, chart | {'selected': None}, chart)):
            route = SimpleNamespace(kind='image', local=False, ordinary=False, translation=None,
                                    image_chart=selection, reading=None)
            with patch('turn_router.generate', return_value=(route, FIRST, [], DETAIL)), \
                 patch('image_chart.save') as save, patch('dialogue_view.build', return_value=VIEW) as build:
                result = app.request('看这张图的八字', client=str(i), stream=False, image_jpeg=loop.BLACK)
                msg = result['message']
                if not selection or not selection['selected']:
                    build.assert_not_called()
                    self.assertEqual(save.called, bool(selection))
                    self.assertNotIn('tianji_view', msg)
                else:
                    self.assertEqual(build.call_args.kwargs, dict(profile=None, chart=chart, kind='image'))
                    self.assertEqual(save.call_args.args[1:], (msg['id'], result['user_message']['id'], chart))
                    self.assertEqual(msg['tianji_view'], VIEW)

    def test_migration_keeps_legacy_rows_without_reconstructing_charts(self):
        app = self.app
        with app.db as db:
            db.execute('DROP TABLE answer_views')
            db.execute("INSERT INTO messages VALUES('old',?,'prior','assistant','旧答','[]','0')", (app.cid,))
            storage.save_detail(db, 'old', DETAIL, kind='professional')
        storage.initialize()
        storage.initialize()
        row = storage.as_message(storage.turn_messages(app.db, app.cid)[0])
        self.assertEqual((row['content'], row['detail']), ('旧答', DETAIL))
        self.assertNotIn('tianji_view', row)
