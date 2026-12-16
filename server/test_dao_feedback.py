"""论道原话与篇幅约束，不调用模型。"""
from unittest import TestCase

from dao_feedback import fit_answer, note, word_limit


class Excerpts(TestCase):
    def test_bad_quote_cannot_carry_a_summary(self):
        text = '先看日支。你把月令说反了。还有别的依据吗？'
        for raw in [None, {}, {'quote': '月支是午', 'point': '误引的结论', 'kind': '提问'}]:
            self.assertEqual(note(raw, text), {
                'kind': '纠正', 'quote': '你把月令说反了。', 'status': '待复核'})

    def test_request_for_example_is_not_an_example(self):
        for text in ['能举个反例吗？', '请给一个反例。', '这算反例吗？']:
            result = note({'kind': '反例', 'quote': '反例', 'point': '已举反例'}, text)
            self.assertEqual(result, {'kind': '提问', 'status': '待复核'})
        text = '我举个反例，二者都有根却没成局。你怎么看？'
        self.assertEqual(note({}, text)['kind'], '反例')

    def test_fallback_is_contiguous_and_short(self):
        text = '先说条件。我的假说是' + '还要比较时支，' * 40 + '有待核算。'
        result = note({'quote': text}, text)
        self.assertIn(result['quote'], text)
        self.assertLessEqual(len(result['quote']), 160)
        self.assertTrue(result['quote'].startswith('我的假说'))
        self.assertNotIn('point', result)

    def test_question_after_intro_is_not_a_claim(self):
        questions = '你说按比例折算，我只有原始数据，能否独立算？分母是什么量？'
        for raw in (None, {}, {'kind': '', 'quote': ''}, {'kind': '其他'}, '错误响应'):
            result = note(raw, '先看比例。' + questions)
            self.assertEqual(result, dict(kind='提问', quote=questions, question=questions, status='待复核'))

    def test_explicit_feedback_survives_failure(self):
        for kind, text in [('纠正', '你说的顺序不对，应该先算分母。'),
                           ('补充条件', '我补充一点，只有分母非零才可以计算。'),
                           ('反例', '我举一个反例，两个样本同分却不同档。')]:
            for raw in (None, {}):
                result = note(raw, '先看原文。' + text + '为什么？')
                self.assertEqual(result, dict(kind=kind, quote=text, status='待复核'))

    def test_correction_before_question_in_same_sentence(self):
        for raw in (None, {}, dict(kind='纠正', quote='你算错了', question='应该怎么改？')):
            self.assertEqual(note(raw, '先看这里。你算错了，应该怎么改？'),
                             dict(kind='纠正', quote='你算错了', question='应该怎么改？', status='待复核'))
        self.assertEqual(note(None, '你把顺序说反了, 能否重算？')['quote'], '你把顺序说反了')
        self.assertEqual(note(None, '你算错了，不能直接相加，怎么改？')['quote'], '你算错了，不能直接相加')
        for text in ['假如你算错了，应该怎么改？', '你是不是算错了，该怎么改？', '你算错了吗？']:
            self.assertEqual(note(None, text)['kind'], '提问')

    def test_negation_in_source_cannot_be_removed(self):
        text = '我认为不能直接比较两者。'
        result = note(dict(kind='补充条件', quote='能直接比较两者', point='可以比较'), text)
        self.assertEqual(result['quote'], text)
        self.assertNotIn('point', result)
        text = '我认为可以比较。 但不能直接比较两者。'
        self.assertEqual(note(None, text)['quote'], text)
        self.assertEqual(note(None, '你算错了。但如何改？')['quote'], '你算错了。')
        text = '补充条件，' + '先取原始值，' * 30 + '但不能直接比较两者。'
        excerpt = note(None, text)['quote']
        self.assertLessEqual(len(excerpt), 160)
        self.assertTrue(text.endswith(excerpt))
        self.assertIn('但不能直接比较两者。', excerpt)

    def test_valid_quote_and_model_summary(self):
        raw = {'kind': '经验', 'quote': '我见过两例', 'point': '有两例', 'question': '怎么核？'}
        self.assertEqual(note(raw, '我见过两例。怎么核？'), dict(raw, status='待复核'))


class Length(TestCase):
    def test_scope_and_overrides(self):
        history = [{'user': '每轮答在250字内。', 'assistant': '改成20字。'}]
        self.assertEqual(word_limit('这次不超过一百二十字', history), 120)
        history.append({'user': '这次不超过一百二十字'})
        self.assertEqual(word_limit('下一步呢？', history), 250)
        self.assertIsNone(word_limit('本轮不限字数', history))
        self.assertEqual(word_limit('这轮90字', history), 90)
        self.assertEqual(word_limit('每轮用八字分析', history), 250)
        history.extend([{'user': '本轮不限字数'}, {'user': '之后每次最多 180 字'}])
        self.assertEqual(word_limit('继续', history), 180)
        history.append({'user': '取消字数限制'})
        self.assertIsNone(word_limit('八字里的日柱怎么看？', history))
        self.assertIsNone(word_limit('继续', [{'user': '请用60字以内回答'}]))

    def test_count_of_characters_in_the_chart_is_not_a_budget(self):
        history = [{'user': '每次至多200字。'}]
        for text in ['每轮只看两字相合。', '以后用八字内部的关系说明。', '用四字组合分析。']:
            self.assertEqual(word_limit(text, history), 200)
        self.assertEqual(word_limit('最多八字', history), 8)

    def test_non_budget_mention_keeps_scope(self):
        for text in ['以后用这两个字判断', '以后用那三个字', '每轮用两字来判断']:
            self.assertIsNone(word_limit(text, []))
        for text in ['每轮请用八字，回答控制在200字以内', '以后用这两个字判断，限200字']:
            self.assertEqual(word_limit(text, []), 200)
            self.assertEqual(word_limit('下一题', [{'user': text}]), 200)
        self.assertEqual(word_limit('以后用两个字回答', []), 2)
        text = '每轮用四字分析，这次最多90字'
        self.assertEqual(word_limit(text, []), 90)
        self.assertIsNone(word_limit('下一题', [{'user': text}]))

    def test_full_sentences_and_main_question(self):
        text = '方向待核。先介绍其他相关的判断。敏感度还需要分值。还想听什么？'
        self.assertEqual(fit_answer(text, 17, '敏感度呢？'), '方向待核。敏感度还需要分值。')
        self.assertEqual(fit_answer(text, None), text)

    def test_negation_and_quotation_stay_intact(self):
        answer = '原话是“可以合。”但不能据此论化。'
        self.assertEqual(fit_answer(answer + '能复算吗？', 8), answer)
        answer = '两字相合。不能据此论化'
        self.assertEqual(fit_answer(answer, 6), answer)
        answer = '两字相合。但是否能化仍待核。'
        self.assertEqual(fit_answer(answer + '其他另论。', 6), answer)
