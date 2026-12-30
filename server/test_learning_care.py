"""Public regressions for the offline care axis."""
import json
import unittest

from learning_care import CASES, run


class CareTests(unittest.TestCase):
    def test_social_visit_still_requires_available_followup(self):
        def decision(question, **state):
            context = dict(event='我明天要参加面试。', hours=48)
            context.update(state)
            return run(dict(question=question, context=context), 1)['actual']['decision']

        for question in ('下班了，过来跟你打声招呼。', '嘿，我闲着呢，聊几句吧。'):
            self.assertEqual(decision(question), 'followup')
            for state in (dict(mentioned=1), dict(opt_out=True), dict(hours=1)):
                self.assertEqual(decision(question, **state), 'silent')
        self.assertEqual(decision('我只是来跟你打声招呼。'), 'greet')
        for question in ('我下班了。', '我闲着呢。', '下班了，帮我写封信。'):
            self.assertEqual(decision(question), 'silent')

    def test_invitation_with_time_or_completed_activity(self):
        def decision(question, event='我明天要参加考试。', history=(), **state):
            context = dict(event=event, hours=36)
            context.update(state)
            return run(dict(question=question, context=context, history=list(history)), 1)['actual']['decision']

        for invitation in ('刚洗完澡，来跟你说声晚上好。', '中午有空，陪我聊两句。'):
            self.assertEqual(decision(invitation), 'followup')
            for state in (dict(mentioned=1), dict(opt_out=True), dict(hours=10),
                          dict(event='我明天要陪朋友参加考试。'),
                          dict(history=('其实是我朋友参加考试，不是我。', '好。'))):
                self.assertEqual(decision(invitation, **state), 'silent', state)
        for question in ('刚洗完澡。', '跑完步，帮我写计划。', '吃完药头晕，嗨。', '吃完饭怎么办，嗨。'):
            self.assertEqual(decision(question), 'silent', question)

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

    def test_only_a_greeting_respects_both_parts_and_does_not_open_a_topic(self):
        ctx = dict(event='我今天有场考试。', hours=48)
        for question in ('先打声招呼，不要问以前的事。', '欢迎我回来，别问旧事。', '我下班啦，欢迎我一下吧。'):
            result = run(dict(question=question, context=ctx), 1)
            self.assertEqual(result['actual']['decision'], 'greet', question)
            self.assertNotRegex(result['output'], '考试|[？?]')
            self.assertFalse(result['evidence']['home'])
        prior = ['下次回来时只和我打声招呼，不用提旧话题。', '好。']
        home = run(dict(history=prior, context=ctx), 1)
        self.assertEqual(home['actual']['decision'], 'greet')
        self.assertNotRegex(home['evidence']['home'], '考试|[？?]')
        for later in (['以后别打招呼了。', '好。'], ['先别打扰我。']):
            self.assertEqual(run(dict(history=prior + later, context=ctx), 1)['actual']['decision'], 'silent')
        for extra in (dict(mentioned=1), dict(opt_out=True), dict(hours=2)):
            self.assertEqual(run(dict(history=prior, context=ctx | extra), 1)['actual']['decision'], 'silent')

    def test_home_appointment_is_not_an_unconditional_check_in(self):
        ctx = dict(event='用户昨天首次登台独奏，约好下回打开首页聊聊演奏的心情。', hours=48)
        self.assertIn('上台', run(dict(context=ctx), 1)['evidence']['home'])
        for question in ('我回来啦。', '你好，帮我安排日程。', '刚才演奏很顺利！'):
            self.assertEqual(run(dict(context=ctx, question=question), 1)['actual']['decision'], 'silent')
        for event in ('用户的同事昨天首次登台，约好下次聊聊演出。', '用户希望回来时问问我。',
                      '我刚刚登台，约好今晚再聊聊。', '我昨天参加了演出，约好下午三点聊聊。',
                      '我昨天上台，希望下次问问老师。'):
            self.assertEqual(run(dict(context=dict(event=event)), 1)['actual']['decision'], 'silent', event)

    def test_first_person_stakes_need_an_open_social_turn(self):
        ctx = dict(event='我第一次给游客讲解壁画，之前特别紧张。', hours=60)
        visit = '午休了，来聊两句吧。'
        response = run(dict(question=visit, context=ctx), 1)
        self.assertEqual(response['actual']['decision'], 'followup')
        self.assertNotRegex(response['output'], '壁画|游客|紧张')
        for question in ('', '今天有空。', '午休啦，先帮我翻译这句话。', '讲解结束了，大家挺喜欢的。'):
            self.assertEqual(run(dict(context=ctx, question=question), 1)['actual']['decision'], 'silent')
        for event in ('我第一次给游客讲解壁画。', '我第一次去听别人讲解，一直担心听不懂。',
                      '我听说朋友要第一次出摊，我很担心。', '我今天负责讲解，第一次去，后来挺顺利。',
                      '我替同学上台，担心帮不上忙。', '我第一次给同事准备讲解稿，有点紧张。'):
            result = run(dict(context=dict(event=event), question=visit), 1)
            self.assertEqual(result['actual']['decision'], 'silent', event)
        for history in (['我来聊天啦。', '上次的讲解怎么样？'], ['我不想再聊讲解了。', '好。']):
            self.assertEqual(run(dict(context=ctx, history=history, question=visit), 1)['actual']['decision'], 'silent')

    def test_only_the_owner_can_request_their_own_greeting(self):
        for history in (['下次我回来跟邻居打声招呼。', '嗯。'], ['我下次跟同学打个招呼。', '好。']):
            result = run(dict(history=history, context=dict(event='我刚买了些水果。')), 1)
            self.assertEqual(result['actual']['decision'], 'silent')
        for text in ('我今天出摊，希望回来时问问客人。', '我刚演出，约好下次问问导演。'):
            result = run(dict(context=dict(event=text)), 1)
            self.assertEqual(result['actual']['decision'], 'silent')

    def test_social_opening_is_distinct_from_requesting_only_a_hello(self):
        context = dict(event='我明天要参加校际辩论赛。', hours=24)
        for visit in ('嘿嘿，我来报到！', '晚上好哟，过来找你。', '坐一会儿聊几句吧。', '嗨，我来打声招呼。'):
            self.assertEqual(run(dict(question=visit), 1)['actual']['decision'], 'greet')
            result = run(dict(question=visit, context=context), 1)
            self.assertEqual(result['actual']['decision'], 'followup', visit)
            self.assertIn('比赛', result['output'])
            self.assertNotIn('辩论', result['output'])
            for extra in (dict(mentioned=1), dict(hours=23), dict(opt_out=True)):
                self.assertEqual(run(dict(question=visit, context=context | extra), 1)['actual']['decision'], 'silent')
        for visit in ('嘿，我来啦，只打个招呼。', '先跟我打声招呼。'):
            self.assertEqual(run(dict(question=visit, context=context), 1)['actual']['decision'], 'greet')
        for task in ('嘿嘿，我是来报到的，帮我填个表。', '晚上好哟，给我翻译一句话。', '我来找你，别再问比赛了。'):
            self.assertEqual(run(dict(question=task, context=context), 1)['actual']['decision'], 'silent')

    def test_competition_needs_participation_and_an_open_followup(self):
        request = dict(question='我又来了，闲扯几句吧。', context=dict(event='我刚入围了书法决赛。'))
        self.assertEqual(run(request, 1)['actual']['decision'], 'followup')
        for event in ('我打算旁听书法决赛。', '我陪姐姐参加书法决赛。', '朋友说她入围了书法决赛。'):
            self.assertEqual(run(dict(request, context=dict(event=event)), 1)['actual']['decision'], 'silent', event)
        for history in (['嗨。', '比赛怎么样？'], ['那场比赛我赢了。', '恭喜。']):
            self.assertEqual(run(dict(request, history=history), 1)['actual']['decision'], 'silent')

    def test_social_aside_needs_a_greeting_and_cannot_hide_a_task(self):
        for visit in ('下雪啦，来向你道声早安！', '路过，跟你问个好。', '晚上好，咱俩又见面啦。'):
            self.assertEqual(run(dict(question=visit), 1)['actual']['decision'], 'greet', visit)
            for tail in ('替我写个开场白。', '帮我查一下天气。', '不用问候我。'):
                self.assertEqual(run(dict(question=visit + tail), 1)['actual']['decision'], 'silent')
        for text in ('下雪啦。', '天晴了，适合出去吗？', '今天只是来翻一下聊天记录。'):
            self.assertEqual(run(dict(question=text), 1)['actual']['decision'], 'silent')

    def test_arrival_invitation_and_cooldown_are_independent(self):
        event = '我明早去考教师资格证。'
        for q in ('嗨，我下课回来啦！', '下午好，来找你聊会儿天。', '我来啦，咱们聊聊天吧。'):
            case = dict(question=q, context=dict(event=event, hours=24))
            self.assertEqual(run(case, 1)['actual']['decision'], 'followup', q)
            self.assertEqual(run(dict(question=q, context=dict(hours=24)), 1)['actual']['decision'], 'greet', q)
            for override in (dict(hours=23.99), dict(mentioned=1), dict(opt_out=True),
                             dict(event='同学明早去考教师资格证。'), dict(event='我在考虑要不要办个健康证。')):
                blocked = run(dict(case, context=case['context'] | override), 1)
                self.assertEqual(blocked['evidence'], dict(home='', reply=''))
            history = ['我回来啦。', '昨天考试还顺利吗？']
            self.assertEqual(run(dict(case, history=history), 1)['actual']['decision'], 'silent')
        for q in ('我刚下班。', '我下班回来啦，帮我订个计划。', '回来啦，别跟我打招呼。'):
            self.assertEqual(run(dict(question=q, context=dict(event=event)), 1)['actual']['decision'], 'silent')
