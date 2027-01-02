"""Production checks on a public synthetic GX example, with fixed writer drafts."""
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import advisory
import streaming
from test_gx_sync import PROFILE, WINDOW, ObservationClock, sample


class NatalReviewTests(unittest.TestCase):
    def chart_input(self, question, prior):
        thread = [dict(role='user', content='我的本命盘呢？'), dict(role='assistant', content=prior)]
        # Capture the real chart and position checks before any writing decision.
        with patch.object(advisory, 'compose', return_value=(prior, [])) as writer:
            advisory.chart_answer(question, {'current_thread': thread}, PROFILE, sample(), WINDOW, [], {}, [], None,
                                  recent=thread, report={'current': True},
                                  clock=ObservationClock.now(ZoneInfo('Asia/Shanghai')), calendar_now={})
        return writer.call_args.args[0]

    def compare(self, data, draft, expected):
        visible = []

        def write(system, payload, purpose, emit):
            for i, char in enumerate(draft):
                emit(char)
                if i == draft.find('。') and '“' not in draft:
                    self.assertTrue(visible, 'first complete sentence must already be visible')
            return draft

        with patch.object(streaming, 'model_text', side_effect=write), \
             patch.object(advisory, 'model_json', return_value={'answer': draft}):
            streamed, _ = advisory.compose(data, {}, visible.append)
            saved, _ = advisory.compose(data, {}, None)
        self.assertEqual(''.join(visible), expected)
        self.assertEqual(streamed, saved)
        self.assertEqual(saved, expected)

    def receipt(self, data, expected):
        visible = []
        draft = '抱歉，之前算错了。我暂时无法确认你的时柱。'
        with patch.object(streaming, 'model_text', side_effect=self.fail) as stream, \
             patch.object(advisory, 'model_json', return_value={'answer': draft}) as writer:
            streamed = advisory.compose(data, {}, visible.append)
            saved = advisory.compose(data, {}, None)
            self.assertEqual(visible, [expected])
            self.assertEqual(streamed, (expected, []))
            self.assertEqual(saved, streamed)
            stream.assert_not_called()
            writer.assert_not_called()

    def test_single_fact_is_complete_before_either_writer_can_contradict_it(self):
        data = self.chart_input('帮我再核对一下我的时柱。', '你的时柱是戊午。')
        for question in (data['question'], '你确定吗？', '请复核我的时柱是不是癸未？', '我的时柱，麻烦再帮我核实。'):
            self.receipt(dict(data, question=question), '核对过了，你的时柱是戊午，和上一答一致。')
        self.receipt(dict(data, memory={}), '核对过了，你的时柱是戊午。')
        for field, value in [('年柱', '己卯'), ('月柱', '丙子'), ('日柱', '戊午'), ('日主', '戊土')]:
            self.receipt(dict(data, question=f'我的{field}，请再核实一下。'), f'核对过了，你的{field}是{value}。')
        day = self.chart_input('请核实我的日主。', '你的日干是戊。')
        self.receipt(day, '核对过了，你的日主是戊土，和上一答一致。')

    def test_prior_statement_never_supplies_the_current_fact(self):
        data = self.chart_input('核实我的时柱。', '你的时柱是癸未。')
        self.receipt(data, '上一答把你的时柱说成了癸未，应更正为戊午。')
        for previous in ('“你的时柱是癸未。”是他的原话。', '假如你的时柱是癸未。', '你的时柱是未知。',
                         '你的时柱是戊午吗？', '你的时柱是戊午，月柱是丙子。'):
            turn = self.chart_input(data['question'], previous)
            self.receipt(turn, '核对过了，你的时柱是戊午。')
            ordinary = '你想再核对哪一项？'
            self.compare(dict(turn, question='你确定吗？'), ordinary, ordinary)
        self.receipt(dict(data, saved_profile={'hour_known': False}), '出生时辰未确定，暂时无法核实时柱。')

    def test_conditions_multiple_fields_and_other_people_still_reach_the_writer(self):
        raw = '我刚才说错了。你的时柱是戊午。'
        data = self.chart_input('核实我的时柱。', '你的时柱是戊午。')
        for question in ('只复述我的时柱。', '核实妹妹的时柱。', '假如时柱是午时呢？', '核实我的时柱和月柱。',
                         '改成晚上八点，再核实我的时柱。', '核实我的时柱，再解释为什么。'):
            self.compare(dict(data, question=question), raw, raw)
        for text in ('如果我刚才说错了，就再看一次。', '我刚才说错了，漏了另一种情况。'):
            self.compare(dict(data, question='还要考虑别的情况吗？'), text, text)
        self.compare(dict(data, question='他当时的原话呢？'),
                     '  “我刚才说错了。”是他的原话。', '“我刚才说错了。”是他的原话。')
        self.compare(dict(data, text_task=True), raw, raw)
        self.compare(dict(data, delivery_language='en'), raw, raw)
        for chart in (dict(data['chart_reading'], status='pending'), {'status': 'ready', 'periods': {}}):
            self.compare(dict(data, chart_reading=chart), raw, raw)

    def test_current_period_only_and_no_unrelated_sources(self):
        day = dict(status='ready', pillar={'ganzhi': '庚戌'})
        chart = dict(status='ready', periods={'day': day})
        data = dict(route='personal', question='复核我的流日。', chart_reading=chart)
        self.receipt(data, '本次核对的流日是庚戌。')
        with patch.object(advisory, 'model_json', side_effect=self.fail):
            self.assertEqual(advisory.compose(data, {'entry': {'quote': '无关资料'}}, None),
                             ('本次核对的流日是庚戌。', []))
        for change in [dict(unavailable_periods=['day']), dict(periods={'day': dict(day, requested_period='明天')}),
                       dict(periods={'day': dict(day, windows=[day, day])})]:
            raw = '要先确定是哪一天。'
            self.compare(dict(data, chart_reading=dict(chart, **change)), raw, raw)

    def test_app_stream_saved_answer_replay_and_new_nonstreamed_turn_agree(self):
        import server
        import storage
        from test_professional_detail import ProfessionalDetailTests

        fixture = ProfessionalDetailTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.enterContext(patch('storage.stamp', return_value='2026-12-02T08:30:00Z'))
        with fixture.db as db:
            db.execute("INSERT INTO messages VALUES('u','c','prev','user',?,'[]',?)",
                       ('我的时柱是什么？', '2026-12-02T08:28:00Z'))
            db.execute("INSERT INTO messages VALUES('a','c','prev','assistant',?,'[]',?)",
                       ('你的时柱是戊午。', '2026-12-02T08:28:02Z'))
            db.execute("INSERT INTO answer_modes VALUES('a','tianji')")
        fixture.model.return_value = dict(route='personal', chart_request='self', reading_focus=['chart'])
        request = '帮我再核对一下我的时柱。'
        stream = Mock(spec=server.TurnStream)
        with patch.object(streaming, 'model_text', side_effect=self.fail):
            reply = fixture.send(request, 'check', stream)
            self.assertEqual(reply['content'], '核对过了，你的时柱是戊午，和上一答一致。')
            self.assertEqual(fixture.deltas(stream), [reply['content']])
            saved = storage.turn_messages(fixture.db, 'c', 'check')[1]
            self.assertEqual(storage.as_message(saved), reply)
            fixture.model.reset_mock()
            self.assertEqual(fixture.send(request, 'check'), reply)
            fixture.model.assert_not_called()
            regular = fixture.send(request, 'check2')
            self.assertEqual(regular['content'], reply['content'])
            self.assertEqual(regular['citations'], [])

    def test_ordinary_followup_does_not_wait_for_a_sentence(self):
        data = dict(question='能具体些吗？', route='chat', answer_mode='renli',
                    memory={'current_thread': [dict(role='assistant', content='日主是戊土。')]})
        visible = []

        def write(system, payload, purpose, emit):
            emit('先')
            self.assertEqual(visible, ['先'])
            emit('试一次。')
            return '先试一次。'

        with patch.object(streaming, 'model_text', side_effect=write):
            reply, _ = advisory.compose(data, {}, visible.append)
        self.assertEqual(reply, ''.join(visible))
