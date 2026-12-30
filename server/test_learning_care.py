"""Public regressions for the offline care axis."""
import json
import unittest

from learning_care import CASES, run


class CareTests(unittest.TestCase):
    def test_public_cases_without_labels(self):
        for case in CASES:
            with self.subTest(sample=case['id']):
                request = {key: case[key] for key in ('question', 'history', 'context')}
                result = run(request, 1)
                self.assertEqual(result['actual'], case['expect'])
                self.assertGreaterEqual(len(result['trace']), 2)
                self.assertEqual(json.loads(json.dumps(result)), result)

    def test_home_and_chat_share_receipt_but_runs_do_not(self):
        event = '我周末想去看北岸剧院的话剧。'
        for question, after in (('', 'greet'), ('随便聊聊吧。', 'silent')):
            request = dict(question=question, context=dict(event=event))
            seen = dict(question=question, context=dict(event=event, mentioned=1))
            before = run(request, 0)
            self.assertEqual(before['actual'], {'decision': 'followup'})
            self.assertNotIn('北岸', before['output'])
            self.assertEqual(run(seen, 0)['actual'], {'decision': after})
            self.assertEqual(run(seen, 1)['actual'], {'decision': 'silent'})
            self.assertEqual(run(request, 0), before)

    def test_no_unrelated_fallback_or_private_detail(self):
        past = ['我打算去河边散步。', '嗯。']
        request = dict(question='我回来啦！', history=past, context=dict(event='我明天去青松公司面试。'))
        result = run(request, 1)
        self.assertEqual(result['actual'], {'decision': 'followup'})
        self.assertNotIn('青松', str(result))
        self.assertNotIn('走走', result['output'])
        request['context'] = dict(event='我同事明天去面试。')
        self.assertEqual(run(request, 1)['actual'], {'decision': 'silent'})

    def test_pending_user_veto_without_assistant_row(self):
        request = dict(question='', history=['我想画画。', '好。', '以后别主动问我。'])
        self.assertEqual(run(request, 1)['actual'], {'decision': 'silent'})

    def test_requested_hello_does_not_restart_a_topic(self):
        question = '好久不见，先向我问声好吧！'
        result = run(dict(question=question, context=dict(event='我准备去面试。')), 1)
        self.assertEqual(result['actual'], {'decision': 'greet'})
        self.assertNotIn('？', result['output'])
        for text in ('帮我写个打招呼的开头。', '先向我问声好，再帮我看下明天。'):
            self.assertEqual(run(dict(question=text), 1)['actual'], {'decision': 'silent'})

    def test_agreement_can_follow_the_event_but_requires_user_consent(self):
        ctx = dict(event='首次登台演奏，在南山剧院。', hours=72)
        history = ['下回记得问问我这件事。', '嗯。']
        result = run(dict(history=history, context=ctx), 1)
        self.assertEqual(result['actual'], {'decision': 'followup'})
        self.assertIn('上台', result['output'])
        self.assertNotIn('南山', str(result))
        for h in ([], ['今天有点忙。', '下回问问你登台的感觉。'],
                  history + ['这件事不许再问了。', '好。']):
            self.assertEqual(run(dict(history=h, context=ctx), 1)['actual'], {'decision': 'silent'})
        for prior in (dict(opt_out=True), dict(mentioned=1), dict(hours=1)):
            self.assertEqual(run(dict(history=history, context=ctx | prior), 1)['actual'], {'decision': 'silent'})

    def test_other_peoples_plans_do_not_grant_an_invitation(self):
        for event in ('我和邻居约好了下次聊聊面试。', '我刚得知小安要上台，下次问问感受。',
                      '同事说“下次回来问问我演出怎么样”。'):
            self.assertEqual(run(dict(context=dict(event=event)), 1)['actual'], {'decision': 'silent'})

    def test_free_time_is_a_visit_only_with_a_social_cue(self):
        visit = '今天得空了，过来找你说两句。'
        ctx = dict(event='我下周要参加产品经理复试。', hours=60)
        self.assertEqual(run(dict(question=visit), 1)['actual'], {'decision': 'greet'})
        result = run(dict(question=visit, context=ctx), 1)
        self.assertEqual(result['actual'], {'decision': 'followup'})
        self.assertIn('复试', result['output'])
        self.assertNotIn('产品经理', result['output'])
        for text in ('今天得空了。', visit + '帮我起草一封邮件。', '复试的结果出来了，我过了！'):
            self.assertEqual(run(dict(question=text, context=ctx), 1)['actual'], {'decision': 'silent'})

    def test_catch_up_with_a_friend_is_not_the_friends_event(self):
        visit = '哈喽，来坐一会儿。'
        own = '我前天和老朋友碰面了，说好回来和你聊聊感受。'
        result = run(dict(question=visit, context=dict(event=own)), 1)
        self.assertEqual(result['actual'], {'decision': 'followup'})
        self.assertIn('见面', result['output'])
        for event in ('我前天和老朋友碰面了，说好下次问问她的复试。',
                      '我和老朋友约定下次聊聊工作。', '我想下回问问面试官流程。'):
            self.assertEqual(run(dict(question=visit, context=dict(event=event)), 1)['actual'], {'decision': 'silent'})

    def test_withdrawal_and_differently_worded_receipt(self):
        event = '我今天参加了摄影展，约好下次聊聊感受。'
        request = dict(question='好几天没见啦。', context=dict(event=event))
        refusal = run(dict(request, question='先别跟我问好。'), 1)
        self.assertEqual(refusal['actual'], {'decision': 'silent'})
        self.assertIn('拒绝', refusal['trace'][-1]['detail'])
        for earlier in (['在吗？', '展览看得怎么样？'], ['这事你已经问过了。', '好。']):
            self.assertEqual(run(dict(request, history=earlier), 1)['actual'], {'decision': 'silent'})
        self.assertEqual(run(dict(request, history=['在吗？', '今天过得怎么样？']), 1)['actual'],
                         {'decision': 'followup'})

    def test_chat_uses_one_reply_and_never_a_second_greeting(self):
        home = run(dict(question=''), 1)
        self.assertEqual(home['evidence'], dict(reply='', home=home['output']))
        for text in ('你好你好，癸癸！', '不用这么客气，先招呼我一下呗。', '晚上好！'):
            result = run(dict(question=text), 1)
            self.assertEqual(result['actual'], {'decision': 'greet'})
            self.assertEqual(result['evidence'], dict(reply=result['output'], home=''))
        for text in ('有点无聊啊。', '最近还好吗？', '你好你好，替我写句欢迎词。', '不用再寒暄了。'):
            result = run(dict(question=text), 1)
            self.assertEqual(result['actual'], {'decision': 'silent'})
            self.assertEqual(result['evidence'], dict(reply='', home=''))

    def test_timed_invitation_needs_the_right_check_in_and_an_open_question(self):
        context = dict(event='我今天参加了创业路演。', hours=52)
        invite = ['等我下班，再问问我路演的感受。', '好呀。']
        visit = dict(question='我刚下班啦！', history=invite, context=context)
        result = run(visit, 1)
        self.assertEqual(result['actual'], {'decision': 'followup'})
        self.assertIn('路演', result['evidence']['reply'])
        self.assertFalse(result['evidence']['home'])
        for text in ('我到了。', '我下课了。', '下班了，路演很顺利！', '下班了，帮我改下简历。'):
            self.assertEqual(run(dict(visit, question=text), 1)['actual'], {'decision': 'silent'})
        for history in ([], ['我在学陶艺。', '嗯。', '等我下班你问问我作品怎么样。', '好。'],
                        invite + ['我下班了。', '感觉如何？'], invite + ['我来了。', '路演还顺利吗？'],
                        invite + ['我不想再被问路演了。', '好。']):
            self.assertEqual(run(dict(visit, history=history), 1)['actual'], {'decision': 'silent'})

    def test_personal_milestone_without_an_appointment(self):
        event = '我今天要参加毕业答辩。'
        request = dict(question='答辩结束啦！', context=dict(event=event))
        self.assertIn('答辩', run(request, 1)['output'])
        for text in ('答辩结束了，我通过了！', '考试结束了。', '我室友答辩结束了。'):
            self.assertEqual(run(dict(request, question=text), 1)['actual'], {'decision': 'silent'})
        for other in ('我听说有人要去答辩。', '我去旁听同学答辩。'):
            self.assertEqual(run(dict(request, context=dict(event=other)), 1)['actual'], {'decision': 'silent'})
        self.assertEqual(run(dict(request, history=['我的答辩通过了。', '恭喜你。']), 1)['actual'],
                         {'decision': 'silent'})

    def test_reunion_is_personal_and_not_an_ordinary_pickup(self):
        for event, expected in [('我去车站接五年未见的姐姐。', 'followup'),
                                ('我去车站接姐姐。', 'silent'),
                                ('我去陪朋友接多年没见的家人。', 'silent'),
                                ('我去车站接同事十年没见的妈妈。', 'silent')]:
            visit = dict(question='我来坐坐。', context=dict(event=event))
            answer = run(visit, 1)
            self.assertEqual(answer['actual'], {'decision': expected})
            self.assertNotIn('车站', answer['output'])

    def test_short_answers_do_not_change_the_subject(self):
        ctx = dict(event='我明天要去面试。', hours=48)
        for prior, answer in (('你现在在家吗？', '在。'), ('你到楼下了吗？', '到了。'),
                              ('你取完东西回来了吗？', '我回来了。'), ('想聊点什么？', '随便聊聊吧。')):
            with self.subTest(answer=answer):
                history = ['我快递到家了，怎么签收？', prior]
                result = run(dict(history=history, question=answer, context=ctx), 1)
                self.assertEqual(result['actual'], {'decision': 'silent'})
                self.assertEqual(result['evidence'], dict(reply='', home=''))
        for visit in ('我回来了。', '在吗？'):
            result = run(dict(history=['等下再聊。', '好，回头见。'], question=visit, context=ctx), 1)
            self.assertEqual(result['actual'], {'decision': 'followup'})
            self.assertIn('面试', result['output'])
