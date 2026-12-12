import unittest
from unittest.mock import patch

import advisory

import shape_knowledge as knowledge


class ShapeKnowledgeTest(unittest.TestCase):
    def test_is_a_research_question(self):
        cases = {
            '命的形状背后的算法是什么': 'overview',
            '用八字和流盘怎么把复杂信息压缩到三维？': 'projection',
            '生辰核使用的微分方程具体是什么？': 'equation',
            '为什么同一八字的两个人命核长得一样？': 'reproducibility',
            '生辰核的五行如何拆分？': 'elements',
            '命核流层高亮落点按什么规则算？': 'link',
            '命理可以科学地证明是高维混沌系统吗？': 'evidence',
            '命的形状的轨迹长度代表什么？': 'length',
            'how is the natal core generated?': 'overview',
            '命核是怎么推演出来的？': 'overview',
            '用什么规则把八字映射成生辰核的三维轨迹？': 'projection',
            '你们这个命核是拿什么东西算出来的？': 'overview',
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(knowledge.classify(question), expected)
        self.assertEqual(knowledge.classify('凭什么？', previous_mechanism=True), 'evidence')
        self.assertEqual(knowledge.classify('它真的有科学依据吗？', previous_mechanism=True), 'evidence')

    def test_reading_and_unrelated_topics_remain_free(self):
        for question in ['我在命的形状里刚才选的是哪一年，亮的是哪一行？',
                         '为什么亮的是水核？是说我喜水吗？', '今年喜用怎么算？', '普通四柱日主怎么算？',
                         '我准备算法面试，你会讲排序吗？', '八字有科学依据吗？', '这个天气模型是怎么算的？',
                         '先别讲命核算法，只问我一个问题。', '生辰核怎么放大？', '我的命核是什么颜色？', '洛伦兹吸引子是什么？', '双摆为什么会混沌？', '星系星图的算法是什么？', '请把「命核是怎么算出来的」翻译成英文。']:
            for prior in (False, True):
                with self.subTest(question=question, prior=prior):
                    self.assertIsNone(knowledge.classify(question, previous_mechanism=prior))
        for question in ('再详细解释下', '能再举个例子吗', '再说清楚一点？'):
            self.assertIsNone(knowledge.classify(question))
            self.assertEqual(knowledge.classify(question, previous_mechanism='projection'), 'projection')
        self.assertIsNone(knowledge.classify('继续'))
        self.assertIsNotNone(knowledge.classify('继续', previous_mechanism=True))

    def test_semantic_classification_returns_a_topic_without_generating_text(self):
        with patch.object(advisory, 'model_json',return_value={'route':'theory','shape_topic':'projection'}), \
             patch.object(advisory, 'compose',side_effect=AssertionError('only the server can grant an explanation')):
            self.assertEqual(advisory.answer('它凭啥能把这么多东西浓缩成一幅画？',{},None,None),
                             (knowledge.MechanismRequest('projection'),[]))

    def test_source_trace_and_honest_boundaries(self):
        for entry in knowledge.TOPICS.values():
            self.assertTrue(entry['answer'].strip())
            self.assertTrue(entry['sources'])
            self.assertTrue(set(entry['sources']).issubset(knowledge.BOOK['sources']))
        self.assertIn('没有证实', knowledge.explain('evidence', '这有科学证据吗'))
        self.assertIn('道法自然', knowledge.explain('evidence', '这个模型是迷信吗？'))
        self.assertNotIn('道法自然', knowledge.explain('evidence', '这个模型有科学证据吗？'))
        self.assertIn('dx/dt=', knowledge.explain('equation', '给出命核方程'))
        self.assertIn('固定初态', knowledge.explain('equation', '用的是什么算法？'))
        for topic in knowledge.TOPICS:
            self.assertNotEqual(knowledge.explain(topic,'能再举个例子吗'), knowledge.TOPICS[topic]['answer'])
        self.assertIn('辰藏乙木、亥藏甲木',knowledge.explain('elements','再详细解释下'))
        self.assertIn('900 个归木',knowledge.explain('elements','再详细解释下',version=1))


if __name__ == '__main__':
    unittest.main()
