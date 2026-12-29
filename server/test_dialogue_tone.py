"""Synthetic writer requests. No model, network, or saved user data."""
import unittest
from unittest.mock import Mock, patch

import advisory_response as writer


class DialogueToneTests(unittest.TestCase):
    def test_verbatim_line_matches_stream_saved_answer_and_replay(self):
        import server
        import storage
        import test_professional_detail as detail

        fixture = detail.ProfessionalDetailTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.enterContext(patch('storage.stamp', return_value='2026-12-28T10:40:00Z'))
        source = 'C# 组，工单 #7，3 * 4 = 12，A_B'
        question = '请把这一行原样抄给我，只要这一行。'
        with fixture.db as db:
            db.execute("UPDATE accounts SET profile=NULL WHERE id='a'")
            db.execute("INSERT INTO messages VALUES('u','c','prev','user',?,'[]',?)",
                       (f'原文是“{source}”。', '2026-12-28T18:39:00+08:00'))
            db.execute("INSERT INTO messages VALUES('a','c','prev','assistant','收到。','[]',?)",
                       ('2026-12-28T18:39:05+08:00',))
            db.execute("INSERT INTO answer_modes VALUES('a','renli')")
        fixture.model.return_value = {'route': 'chat'}
        stream = Mock(spec=server.TurnStream)
        with patch('streaming.model_text', side_effect=AssertionError('unexpected rewrite')):
            answer = fixture.send(question, 'copy', stream)
        self.assertEqual(fixture.deltas(stream), [source])
        self.assertEqual(answer['content'], source)
        saved = storage.turn_messages(fixture.db, 'c', 'copy')[1]
        self.assertEqual(storage.as_message(saved)['content'], source)
        self.assertEqual(fixture.send(question, 'copy'), answer)

    def test_verbatim_line_is_scoped_to_an_unambiguous_current_source(self):
        source = '零件 #52  A_B * 8'
        row = dict(role='user', content=source)
        turn = dict(route='chat', answer_mode='renli', question='请逐字抄写上一行。',
                    memory={'current_thread': [row]}, text_task=True)
        for given, expected in ((source, source), ('“别动引号。”', '“别动引号。”'),
                                ('原文：「记得带伞。」', '记得带伞。'), ('原句为"A * 2"', 'A * 2')):
            memory = {'current_thread': [dict(row, content=given)]}
            self.assertEqual(writer.compose(dict(turn, memory=memory), {}, None, None, model_json=self.fail),
                             (expected, []))
        for change in (
            dict(question='请逐字抄写上一行，再解释含义。'),
            dict(question='请把上一行改得简短些。'),
            dict(delivery_language='en'),
            dict(memory={'archive': [dict(row, is_current=False)]}),
            dict(memory={'current_thread': [dict(row, content='接下来每句都翻译成英文'), row]}),
            dict(memory={'current_thread': [dict(row, content='甲\n乙')]}),
            dict(memory={'current_thread': [dict(row, content='原文是“甲”和“乙”。')]}),
            dict(memory={'current_thread': [dict(row, content='原文是“甲”，乙也行。')]}),
            dict(memory={'current_thread': [row, dict(role='assistant', content='建议改成：稍后到。')]}),
        ):
            with self.subTest(change=change):
                model = Mock(return_value={'answer': '**普通回答**'})
                result = writer.compose(dict(turn, **change), {}, None, None, model_json=model)
                model.assert_called_once()
                self.assertEqual(result, ('普通回答', []))

    def test_correction_and_withdrawal_stay_with_the_speaker(self):
        turn = dict(route='chat', answer_mode='renli', question='想学陶艺的是我哥。以后别拿这件事打比方了。',
                    memory={'current_thread': [{'role': 'assistant', 'content': '你的陶艺课选好了吗？'}]},
                    companion_preferences={'confirmed': '放假想和哥哥做点陶器。'})
        system = writer.answer_instructions(turn)[0]
        self.assertIn('撤回', system)
        self.assertIn('不从生辰', system)
        self.assertNotIn('陶', system)
        self.assertNotIn('85字', system)

    def test_verified_reading_keeps_sections_across_json_and_stream(self):
        lead = '只看这一个月，还不能说整年都适合换工作或搬家。'
        body = lead + '\n\n事业\n要问整年，还要看后续的变化。\n\n居住\n租约到期的日子也影响选择。'
        turn = dict(route='personal', question='换工作和搬家，能放在一起看看吗？',
                    chart_reading={'status': 'ready'}, position_checks={'字位': {'已知柱': {'日': '甲子'}}})
        visible = []

        def stream(system, data, purpose, emit):
            self.assertIn('85字', system)
            self.assertIn('节间空一行', system)
            self.assertNotIn('不用标题', system)
            self.assertEqual(data, turn)
            for part in (lead + '\n', '\n事', body[len(lead) + 3:]):
                emit(part)

        def reply(system, data, purpose):
            self.assertIn('85字', system)
            return {'answer': body, 'source_ids': []}

        with patch('streaming.model_text', side_effect=stream) as model:
            streamed = writer.compose(turn, {}, visible.append, None, model_json=self.fail)
            model.assert_called_once()
        self.assertEqual(streamed, (body, []))
        self.assertEqual(''.join(visible), body)
        self.assertEqual(writer.compose(turn, {}, None, None, model_json=reply), streamed)

    def test_source_header_is_not_part_of_the_preview(self):
        source = {'book': '合成册', 'chapter': '测试篇', 'quote': '因时而异。'}
        lead = '这句话只适用于这里说的月份。'
        turn = dict(route='theory', question='换个月还能这样解释吗？')
        visible = []

        def stream(system, data, purpose, emit):
            self.assertIn('85字', system)
            self.assertNotIn('节间空一行', system)
            self.assertEqual(data['quote_options']['〖引1〗']['id'], 'S1')
            for chunk in ('["S', '1"]\n' + lead, '\n\n〖引', '1〗。'):
                emit(chunk)

        with patch('streaming.model_text', side_effect=stream):
            text, refs = writer.compose(turn, {'gx-test': source}, visible.append, None, model_json=self.fail)
        self.assertEqual(text, lead + '\n\n“因时而异”。')
        self.assertEqual(''.join(visible), text)
        self.assertEqual(refs, [{'book': '合成册', 'chapter': '测试篇'}])

    def test_specialized_requests_do_not_acquire_a_second_introduction(self):
        for turn in (
            dict(route='personal', question='那两人怎么分工？', pair_reading={'day_comparison': '已显示的开头'}),
            dict(route='personal', question='还缺什么？', chart_limit='hour_unknown'),
            dict(route='theory', question='“因时而异”出自哪里？'),
            dict(route='chat', question='我的八字呢？', answer_mode='renli', text_task=True, delivery_language='en'),
        ):
            with self.subTest(question=turn['question']):
                self.assertNotIn('85字', writer.answer_instructions(turn)[0])
