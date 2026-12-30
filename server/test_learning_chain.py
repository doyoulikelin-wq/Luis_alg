"""Cross-check the active subject at three separate lab boundaries."""
import unittest

import learning_context
import learning_intent
import learning_tools


class SubjectBoundary(unittest.TestCase):
    @staticmethod
    def decide(history, question):
        case = dict(history=history, question=question, context={})
        return tuple(policy.run(case, 1) for policy in
                     (learning_context, learning_intent, learning_tools))

    def test_sister_then_return_to_account(self):
        history = ['只看我妹妹今年的事业运。', '好，先说妹妹。']
        context, intent, tool = self.decide(history, '那明年呢？')
        self.assertEqual(context['actual'], dict(subject='other', continuity='continue'))
        # 问妹妹的运势属于单人解读，不能调用本人的命盘。
        self.assertEqual(intent['actual']['action'], 'personal')
        self.assertFalse(context['evidence']['profile_revision'])
        self.assertEqual(tool['actual']['window'], 'none')
        self.assertEqual(tool['evidence']['tool'], 'none')
        self.assertNotIn('profile', tool['evidence'])

        context, intent, tool = self.decide(history, '现在换回我自己，明年的事业运如何？')
        self.assertEqual(context['actual'], dict(subject='self', continuity='switch'))
        self.assertEqual(intent['actual']['action'], 'personal')
        self.assertEqual(tool['actual']['window'], 'next_year')
        self.assertTrue(tool['evidence']['continuous'])

    def test_expired_subject_does_not_default_to_account(self):
        history = ['这次只说妹妹的工作运。', '嗯，先聊她。']
        for text in ('喝口水。', '窗外下雨了。', '雨又停了。', '阳光真好。',
                     '有只小鸟。', '它飞走了。', '我关上窗了。'):
            history.extend([text, '嗯。'])
        context, intent, tool = self.decide(history, '说回之前的事业运，明年呢？')
        self.assertTrue(context['actual']['subject'] == 'other'
                        or context['actual']['continuity'] == 'clarify')
        self.assertNotIn(intent['actual']['action'], ('personal', 'profile'))
        self.assertEqual(tool['evidence']['tool'], 'none')
        self.assertNotIn('profile', tool['evidence'])
