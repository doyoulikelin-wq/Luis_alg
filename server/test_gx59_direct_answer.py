"""Exercise the writer with synthetic corrections, including split stream chunks."""
import unittest
from unittest.mock import Mock, patch

import advisory_prompts
import advisory_response
import feng_shui


class DirectAnswerTests(unittest.TestCase):
    def test_writing_rule_follows_evidence_but_leaves_tasks_and_chat_alone(self):
        style = advisory_prompts.READING_STYLE
        for extra in (
            dict(route='personal', pair_reading={'day_comparison': '合成的日干关系'}),
            dict(route='personal', chart_reading={'status': 'ready', 'reading_notes': {'check': '合成条目'}},
                 position_checks={'字位': {'已知柱': {'日': '甲子'}}}),
            dict(route='chat', daily_fortune={'scope': 'general'}),
        ):
            with self.subTest(extra=extra):
                system = advisory_response.answer_instructions(dict(question='眼下怎么安排？', **extra))[0]
                self.assertTrue(system.endswith(style))
                self.assertEqual(system.count(style), 1)
        self.assertTrue(feng_shui.DETAIL.endswith(style))
        self.assertNotIn(style, feng_shui.SUMMARY)
        for extra in (dict(route='chat', answer_mode='renli'), dict(route='theory', text_task=True),
                      dict(route='personal', delivery_language='en')):
            system = advisory_response.answer_instructions(dict(question='接着说。', **extra))[0]
            self.assertNotIn(style, system)

    def test_meaningful_corrections_survive_both_delivery_formats(self):
        for question, left, right in (
            ('藏在地支里的字也算透干吗？', '藏干不等', '于透干。要看同一个字有没有出现在天干。'),
            ('时辰没记，每种排法都一样可能吗？', '列出所有排法不代', '表每种都一样可能。实际时辰要查出生记录。'),
        ):
            with self.subTest(question=question):
                turn = dict(route='theory', question=question)
                answer = left + right
                model = Mock(return_value={'answer': answer})
                self.assertEqual(advisory_response.compose(turn, {}, None, None, model_json=model), (answer, []))
                model.assert_called_once()
                self.assertTrue(model.call_args.args[0].endswith(advisory_prompts.READING_STYLE + advisory_prompts.JSON_REPLY))

                def stream(system, data, purpose, emit):
                    self.assertTrue(system.endswith(advisory_prompts.READING_STYLE + advisory_prompts.TEXT_REPLY))
                    emit(left)
                    emit(right)

                visible = []
                with patch('streaming.model_text', side_effect=stream) as writer:
                    result = advisory_response.compose(turn, {}, visible.append, None, model_json=self.fail)
                writer.assert_called_once()
                self.assertEqual(result, (answer, []))
                self.assertEqual(''.join(visible), answer)
