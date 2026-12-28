"""Synthetic multi-turn dialogue and incremental evidence regressions. No credentials."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import advisory as chat
from advisory_prompts import RENLI, RENLI_CHAT, PROFESSIONAL, JSON_REPLY, TEXT_REPLY
import streaming
from storage import Fault

def record(role, content, current=True):
    return {'role':role,'content':content,'is_current':current}

def upstream(parts):
    def respond(system,data,limit,on_delta):
        for part in parts:
            on_delta(part)
        return ''.join(parts)
    return respond


class AppVoiceTests(unittest.TestCase):
    def test_identical_news_can_mean_different_things_in_different_threads(self):
        question = '今天领到门卡了，照片里我还眨着眼。'
        for prior in ('四年前只敢在剧团门口看，今年终于考进去了。',
                      '这批工作照我给大家拍，目标是零废片。'):
            memory = {'current_thread':[record('user', prior), record('assistant', '后来呢？')]}
            with (self.subTest(prior=prior),
                  patch.object(chat, 'model_json', return_value={'route':'chat'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                chat.answer(question, memory, None, None, on_delta=lambda _:None, on_mode=lambda _:None)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertEqual(system, RENLI_CHAT + TEXT_REPLY)
                self.assertEqual((data['memory'], data['question']), (memory, question))
                self.assertNotIn(prior, system)

    def test_a_feeling_word_does_not_force_listening_over_a_request(self):
        # The same practical task can include the speaker's or somebody else's feelings.
        # The writer must see the difference in the question, not a competing system task.
        preference = {'confirmed': '平时想有人听我说完。'}
        instructions = set()
        for topic in ('朋友说项目取消了', '朋友抱怨项目取消了', '我很难过，朋友的项目取消了'):
            question = topic + '，我怎么安慰她？给两个做法。'
            with (self.subTest(topic=topic),
                  patch.object(chat, 'model_json', return_value={'route':'chat'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['两个做法。'])) as writer):
                chat.answer(question, {'current_thread':[]}, None, None, on_delta=lambda _:None,
                            on_mode=lambda _:None, companion=lambda _:preference)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertEqual(data['question'], question)
                self.assertEqual(data['companion_preferences'], preference)
                self.assertNotIn(preference['confirmed'], system)
                instructions.add(system)
        self.assertEqual(len(instructions), 1)

    def test_message_for_somebody_else_after_a_correction_keeps_the_requested_words(self):
        memory = {'current_thread':[record('user', '姐姐给我推荐了这个班。'),
                                    record('assistant', '她也想去吗？')]}
        question = '是我报名。替我给老师写一句确认，原样保留“先问一下周三还有没有位置”。'
        parts = ['老师好，我想报名，', '先问一下周三还有没有位置。']
        visible = []
        with (patch.object(chat, 'model_json', return_value={'route':'chat','chart_request':'text_task'}),
              patch.object(streaming, 'model_text', side_effect=upstream(parts)) as writer):
            result = chat.answer(question, memory, {'birthplace':'北京'}, None, on_delta=visible.append,
                                 on_mode=lambda _:None, companion=self.fail, previous_mode='tianji')
        writer.assert_called_once()
        system, data, *_ = writer.call_args.args
        self.assertTrue(system.startswith(RENLI))
        self.assertTrue(data['text_task'])
        self.assertEqual((data['question'], data['memory']), (question, memory))
        self.assertNotIn('saved_profile', data)
        self.assertEqual((visible, result), (parts, (''.join(parts), [])))

    def test_ordinary_requests_keep_their_facts_even_if_the_router_only_says_chat(self):
        invitation = record('user', '邻居约我替他带一周的狗，我只能去一次。')
        budget = record('user', '16份点心，预算90元。蛋挞4元，蛋糕7元，两种都要。')
        supplies = record('user', '两组各14人，胶棒一盒12支，只能领整盒。')
        for prior, question, hint in [
                (invitation, '癸癸，这事儿我到底怎么跟邻居开口才好？', '不补时间、期限、理由或承诺'),
                (invitation, '一条回信怎么写比较合适？', '不替别人表态'),
                (record('user', '帮我们合盘。'), '他说“要不试试合盘”，怎么回绝好？', '只用给定事实'),
                (budget, '要尽量多买蛋糕，能帮我配一下两种各要几份吗？', '每份差价'),
                (supplies, '那两组各要几盒？', '首句只给可行结论'),
                (supplies, '再多来三个人，还够不够？', '首句只给可行结论'),
                (invitation, '27根彩绳分给五组，怎么分？', '首句只给可行结论'),
                (budget, '蛋糕要是占一半，另付8元运费，这点钱还差多少？', '无解或缺条件就直说'),
                (budget, '刚才的预算改成70元，两样各8份，合起来够不够？', '逐一核对全部限制')]:
            memory = {'current_thread':[prior, record('assistant', '知道了。')]}
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', return_value={'route':'chat'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                chat.answer(question, memory, None, None, on_delta=lambda _:None, on_mode=lambda _:None)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertTrue(system.startswith(RENLI_CHAT))
                self.assertEqual(system.count(hint), 1)
                self.assertNotIn('按八字', system)
                self.assertFalse(data.get('text_task'))
                self.assertEqual((data['memory'], data['question']), (memory, question))

    def test_only_an_active_optimization_goal_replaces_the_first_sentence_rule(self):
        # 18 portions, 128 total, fee 9: the 29 left after 18 cheap items buys
        # nine upgrades at 3 each. A tenth would cost 129 in total.
        choices = '128元买18份，贝果5元，酥饼8元，另收9元配送费。'
        for prior, question, optimize in [
                (choices + '酥饼尽量多。', '两种各要几份？', True),
                ('展览要32张卡片，8张一包11元，5张一包8元。', '两种各买几包最划算？', True),
                (choices, '两种各要几份？尽量少写几句。', False),
                (choices + '酥饼尽量多。', '换个话题，午饭25元，12元一份，买两份行吗？', False)]:
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':'示例'}]) as model):
                chat.answer(question, {'current_thread':[record('user', prior)]}, None, None, on_mode=lambda _:None)
                system = model.call_args.args[0]
                self.assertEqual('每份差价' in system, optimize)
                self.assertEqual('仅当总量固定、两档中要多选高价项时' in system, optimize)
                self.assertEqual('首句只给可行结论' in system, not optimize)

    def test_a_brief_decline_keeps_only_the_requested_alternative(self):
        history = [record('user', '我不方便代收快递，想让他去问问前台。')]
        for question, refusal in [('帮忙拟一句就行。', True),
                                  ('这张图前面配句啥？', True),
                                  ('后头搭一句怎么写？', True),
                                  ('替我写一句婉拒，再建议对方问一下门店。', True),
                                  ('我不接这单，帮我回一句，不要提供替代去处。', True),
                                  ('不发内部文档，但公开链接可以发，给这张图配文。', True),
                                  ('帮我拟一句，我不留手机号，可以用工作邮箱。', True),
                                  ('我没法替室友跑腿，但愿意整理资料。帮我回句话。', True),
                                  ('帮我回一句谢谢她。', False),
                                  ('接着演，我不想参加，但可以把车借给你。', False),
                                  ('他婉拒了我，让我去问总台，帮我回一句谢谢。', False)]:
            for route in ({'route':'chat'}, {'route':'chat', 'chart_request':'text_task'}):
                with (self.subTest(question=question, route=route),
                      patch.object(chat, 'model_json', return_value=route.copy()),
                      patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                    chat.answer(question, {'current_thread':history}, None, None,
                                on_delta=lambda _:None, on_mode=lambda _:None)
                    writer.assert_called_once()
                    system, data, *_ = writer.call_args.args
                    self.assertEqual('仅当用户给出或要求另一种选择时' in system, refusal)
                    self.assertNotIn('建议先问', system)
                    self.assertEqual(data['question'], question)

    def test_mentions_and_other_speakers_do_not_create_an_assignment(self):
        budget = record('user', '矿泉水25元一箱，果茶48元一箱，最多花100元。')
        for question, rows in [
                ('她问我果茶买几箱，没等我说话就下单了。', [budget]),
                ('你还记得她当时怎么回复我的吗？', []),
                ('同事发来一句“这条我咋回她”，我没理。', []),
                ('下班这么晚，我现在到底怎么回家？', [budget]),
                ('我在写一本书，每天写两小时够不够？', []),
                ('刚接到一份工作，提前20分钟报到够不够？', [budget]),
                ('今天拍了三张照片，每张修10分钟够不够？', []),
                ('坐车要40分钟，我提前一小时出门够不够？', []),
                ('烤箱调到180度够不够？', [budget]),
                ('成年人最少要睡几小时？', [budget]),
                ('每天至少练8分钟，最后一周怎么分配？', [budget]),
                ('那还够不够？', [record('user', '走到会场需要35分钟，我留了45分钟。')]),
                ('我等了50分钟了，听我说，够不够？', [budget]),
                ('刚买几张贴纸就花了25块，真心疼。', []),
                ('我不想搬家，又不想通勤，怎么选都是亏。', [budget]),
                ('那两种各要几份？', [dict(budget, is_current=False), record('assistant', budget['content'])])]:
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':'示例'}]) as model):
                chat.answer(question, {'current_thread':rows}, None, None, on_mode=lambda _:None)
                self.assertEqual(model.call_args.args[0], RENLI_CHAT + JSON_REPLY)

    @patch.object(streaming, 'PROVIDER', 'openai')
    def test_low_reasoning_is_reserved_for_constrained_choices_in_ordinary_chat(self):
        order = record('user', '128元买18份，贝果5元，酥饼8元，邮费9元。酥饼尽量多。')
        capacity = record('user', '总容量42格，甲每份7格，乙每份4格，两类至少各两份。甲尽量多。')
        split = record('user', '要配16个，甲每个7，乙每个11。乙尽量多。')
        prices = record('user', '大包9根收17，小包5根收11，至少凑到37根。')
        for question, rows, optimize in [
                ('预算一百元，两款每份五元或八元，要十五份，贵的最多能买几份？', [], True),
                ('总容量50格，三种包装各占6、8、13格，每种至少一件。怎么组合能尽量多装？', [], True),
                ('剩20元，6支一包8元，两排各5人，均分给大家，能多分就多分，买几包？', [], True),
                ('6支一包8元，买2包给五个人分，能多分吗？', [], False),
                ('预算改成一百二十元，两种各买多少？', [order], True),
                ('我就一百三十块，两样拿多少？合起来多少钱？', [split], True),
                ('预算改为130，配送加4，还是按130算，哪种拿多少？', [split], True),
                ('哪种拿多少？', [order], True),
                ('哪样要几份？', [order], True),
                ('总额128元，配送费9元，哪类单价更低？', [order], True),
                ('哪种运动适合初学者？', [order], False),
                ('哪样更适合面试穿？', [order], False),
                ('哪类小说读起来轻松？', [order], False),
                ('一共怎么花最少？', [prices], True),
                ('一共花多少？', [prices], False),
                ('两样拿多少？费用呢？', [dict(split, is_current=False)], False),
                ('那配送费收十二元呢？', [order], True),
                ('总容量变成三十八格呢？', [capacity], True),
                ('那两种各买几份？', [dict(order, is_current=False), record('assistant', order['content'])], False),
                ('那配送费收十二元呢？', [order, record('user', '换个话题。')], False),
                ('上午和下午各练几分钟？', [order], False),
                ('哪种组合最划算？', [], False),
                ('要5份和8份，单价6元和9元，合计多少钱？尽量少说几句。', [], False),
                ('预算100元，8元一份，最多能买几份？', [], False)]:
            with self.subTest(question=question, optimize=optimize):
                data = dict(route='chat', answer_mode='renli', question=question, memory={'archive':rows})
                before = deepcopy(data)
                request = streaming.chat_request('writer', data, 'answer')
                expected = (streaming.SOL, 'low') if optimize else ('gpt-6.1-terra', 'none')
                self.assertEqual((request['model'], request['reasoning_effort']), expected)
                self.assertEqual(data, before)

    def test_pair_context_follows_the_users_across_partial_birth_details(self):
        history = [record('user', '想给两位队友合盘，生日都有。'),
                   record('assistant', '他们的时间呢？'),
                   record('user', '一个有出生记录，另一个的中午十二点是我估填的。'),
                   record('assistant', '那就用十二点看宫位。')]
        for question, rows in [('合盘要给哪些信息？', []), ('这样算靠谱吗？', history),
                               ('告诉我合盘需要哪些资料。', []),
                               ('他说不知道具体时辰，我俩合盘该怎么填？', []),
                               ('我想问我和对象合盘需要哪些资料？', []),
                               ('他说不知道具体时辰，我想问我俩合盘该怎么填？', []),
                               ('时间是随便填的，家里也没人记得了。', history),
                               ('对方的出生时间是估的，还能看吗？',
                                [record('user', '请问我和对象合盘怎么填？')]),
                               ('还差哪些资料？', history), ('那另一位呢？', history),
                               ('那还能看吗？', history + [record('user', '她只知道是早上，八点是估的。')]),
                               ('我们想了解合盘，不用看风水。', []),
                               ('只想了解西洋占星合盘的方法。', history)]:
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', return_value={'route':'chat','chart_request':'other'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                chat.answer(question, {'current_thread':rows}, {'birthplace':'北京'}, None,
                            on_delta=lambda _:None, on_mode=lambda _:None, companion=self.fail)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertTrue(system.startswith(RENLI))
                self.assertIn('指定的体系', system)
                self.assertIn('按八字', system)
                self.assertIn('估填', system)
                self.assertNotIn('十二点', system)
                self.assertEqual((data['question'], data['memory']['current_thread']), (question, rows))
                self.assertNotIn('saved_profile', data)

    def test_joint_request_continues_across_missing_time_boundary_and_score(self):
        rows = []
        for question in ('我和朋友想合盘。', '第二个人还要填哪些资料？', '她的时辰没有记录。',
                         '可能在两个时辰交界，怎么分？', '图里标的76分是成功概率吗？'):
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', return_value={'route':'chat','chart_request':'other'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                chat.answer(question, {'current_thread':rows}, None, None,
                            on_mode=lambda _:None, on_delta=lambda _:None)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertEqual(data['memory']['current_thread'], rows)
                self.assertIn('按八字', system)
                self.assertIn('必要缺项', system)
                self.assertIn('未知', system)
                self.assertIn('占位', system)
                self.assertIn('分开核对', system)
                self.assertIn('样本', system)
                self.assertNotIn('76', system)
            rows += [record('user', question), record('assistant', '示例')]

    def test_conversational_pair_request_keeps_birth_date_questions_in_scope(self):
        for start, question in [('我们想合个盘。', '那我得去问她的生日吗？'),
                                ('能给两个人合一下盘吗？', '能拿我自己的八字推算他的生日吗？'),
                                ('想给我俩合个盘。', '他的生日我还不知道。')]:
            history = [record('user', start), record('assistant', '你们已经有什么资料？')]
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', return_value={'route':'chat','chart_request':'other'}),
                  patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer):
                chat.answer(question, {'current_thread':history}, None, None,
                            on_mode=lambda _:None, on_delta=lambda _:None)
                writer.assert_called_once()
                system, data, *_ = writer.call_args.args
                self.assertIn('不能从一人的八字推出另一人的生日', system)
                self.assertEqual(data['memory']['current_thread'], history)
                self.assertEqual(data['question'], question)

    def test_image_score_has_evidence_guidance_without_an_unsolicited_reading(self):
        import chat_images
        from test_chat_images import WHITE
        with patch.object(streaming, 'model_text', side_effect=upstream(['示例'])) as writer:
            chat_images.answer('上面的评分能说明成功率吗？', [WHITE], {}, None, None,
                               lambda _:None, answer_mode='renli')
        writer.assert_called_once()
        system = writer.call_args.args[0]
        self.assertIn('样本', system)
        self.assertIn('概率', system)
        self.assertNotIn('按八字', system)

    def test_pair_hint_does_not_come_from_other_threads_assistant_or_cancelled_tasks(self):
        pair = record('user', '帮我们合盘。')
        stop = record('user', '先别合盘了，聊点别的。')
        for question, rows in [
                ('还差什么？', [dict(pair, is_current=False), record('assistant', '你要合盘吗？')]),
                ('我买到票了！', [pair, stop]),
                ('不用合盘了，陪我聊会儿。', [pair]),
                ('先别谈命盘，听我说就好。', [pair]),
                ('不要算了，先停一下。', [pair]),
                ('家里还剩半棵白菜，晚上做什么好？', [pair]),
                ('他连我生日都忘了，真烦。', [pair]),
                ('不知道生日礼物挑什么。', [pair]),
                ('我去问她怎么过生日吧。', [pair]),
                ('不知道生日祝福怎么说。', [pair]),
                ('我问的是星盘，得给出生时间吗？', [pair]),
                ('先不用给他们合一下盘了。', [pair]),
                ('要去问他生日吗？', [record('user', '她说想合个盘。')]),
                ('要去问他生日吗？', [record('user', '帮我结合盘面解释一下日主。')]),
                ('他问我合盘需要哪些资料，我想婉拒。', []),
                ('同事刚问我和对象合盘需要哪些资料。', []),
                ('他想问我合盘的事，我想婉拒。', [pair]),
                ('八字里什么是日主？', [pair]),
                ('图上说再等15分钟，我们来得及吗？', [pair]),
                ('这回英语考了86分！', [pair]),
                ('两个人出差也要补票？', [pair]),
                ('对方的信息我都懒得回了。', [pair]),
                ('她的时辰没记载。', [record('user', '我朋友想合盘。')]),
                ('图里的匹配分是什么意思？', [pair, stop]),
                ('然后呢？', [pair, record('user', '我今晚打算煮面。')]),
                ('还缺什么？', [pair, record('user', '这事先停一下。')]),
                ('那另一位呢？', [record('user', '同事跟我说朋友想去合盘。')]),
                ('你猜后来怎么了？', [pair, record('user', '不看八字了，说说我今天遇到的事。')]),
                ('这个词什么意思？', [record('user', '翻译这句：你会合盘吗？')])]:
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':'示例'}]) as model):
                chat.answer(question, {'archive':rows}, None, None, on_mode=lambda _:None)
                self.assertEqual(model.call_args.args[0], RENLI_CHAT + JSON_REPLY)

    def test_ordinary_writer_drops_known_pair_on_exit_and_stays_out(self):
        # Isolate the ordinary writer from the separate two-chart calculator.
        pair = record('user', '合盘。甲方壬子 癸卯 甲寅 丙寅，乙方辛酉 丁酉 乙卯 丁亥。')
        stop = record('user', '现在不合盘了，咱们说点别的。')
        for question, rows in [(stop['content'], [pair]), ('还差哪些资料？', [pair, stop])]:
            with (self.subTest(question=question),
                  patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':'示例'}]) as model):
                chat.answer(question, {'current_thread':rows}, None, None, ordinary=True,
                            previous_mode='tianji', on_mode=lambda _:None)
                self.assertEqual(model.call_args.args[0], RENLI_CHAT + JSON_REPLY)

    def test_current_turn_correction_and_memory_reach_the_writer_once(self):
        question = '怕吵的是我妹，我喜欢热闹。'
        archive = [record('user', '我妹妹不喜欢去音乐节。', current=False),
                   record('assistant', '换个安静地方？'), record('user', '你记错了。'),
                   record('assistant', '先缓缓，先去河边散步？'),
                   record('assistant', '别的会话。', current=False)]
        modes, seen = [], []
        parts = ['我记反了。', '河边那条建议划掉。']
        with (patch.object(chat, 'model_json', return_value={'route':'chat'}) as router,
              patch.object(streaming, 'model_text', side_effect=upstream(parts)) as writer):
            result = chat.answer(question, {'archive':archive}, {'birthplace':'北京'}, None,
                                 on_delta=seen.append, on_mode=modes.append, previous_mode='tianji')
        router.assert_called_once()
        writer.assert_called_once()
        self.assertEqual((modes, seen, result), (['renli'], parts, (''.join(parts), [])))
        system, data, *_ = writer.call_args.args
        self.assertTrue(system.startswith(RENLI_CHAT))
        self.assertIn('重复的铺垫词', system)
        self.assertIn('连问两轮', system)
        self.assertNotIn('河边', system)
        self.assertNotIn(chat.PERSONA, system)
        self.assertEqual(data['question'], question)
        self.assertEqual(data['memory']['archive'], archive)
        self.assertNotIn('saved_profile', data)  # The correction concerns noise, not birthplace.
        self.assertEqual(data['evidence'], {})

    def test_declining_a_reading_can_still_recall_a_preference_from_a_long_archive(self):
        question = '先别看风水了，我上次说最喜欢喝什么来着？'
        prior = {'current_thread':[], 'past_excerpts':[]}
        preference = record('user', '我平时喝无糖冰美式。', current=False)
        route = {'route':'chat', 'memory_terms':['冰美式']}
        modes = []
        def lookup(query):
            self.assertIn('冰美式', query)
            return dict(prior, past_excerpts=[preference])
        with patch.object(chat, 'model_json', side_effect=[route, {'answer':'无糖冰美式。'}]) as model:
            chat.answer(question, prior, None, None, lookup=lookup, on_mode=modes.append,
                        previous_mode='tianji', ordinary=True)
        self.assertEqual(modes, ['renli'])
        self.assertEqual(model.call_args.args[1]['memory']['past_excerpts'], [preference])

    def test_unrelated_archive_cannot_change_voice_or_trigger_rewrite(self):
        archive = [record('assistant', '先走一点，先试一下？', current=False),
                   record('assistant', '几点吃饭？')]
        text = '先加一点水，再加一点盐。'
        with patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':text}]) as model:
            answer = chat.answer('汤怎么调味？', {'archive':archive}, None, None, on_mode=lambda _:None)
        self.assertEqual([call.args[2] for call in model.call_args_list], ['routing','answer'])
        self.assertEqual(model.call_args.args[0], RENLI_CHAT + JSON_REPLY)
        self.assertEqual(answer, (text, []))

    def test_ongoing_translation_keeps_target_and_quoted_question(self):
        memory = {'current_thread':[record('user','我想合盘。'),
                                    record('user','接下来都翻译成英文，只要译文。'),
                                    record('assistant','Shall we go?'), record('assistant','Where to?')]}
        route = {'route':'chat', 'chart_request':'text_task', 'delivery_language':'en'}
        modes = []
        with (patch.object(chat, 'model_json', return_value=route),
              patch.object(streaming, 'model_text', side_effect=upstream(['What is my chart?'])) as writer):
            chat.answer('我的八字是什么？', memory, {'birthplace':'北京'}, None, on_delta=lambda _:None,
                        on_mode=modes.append, previous_mode='tianji')
        system, data, *_ = writer.call_args.args
        self.assertEqual(modes, ['renli'])
        self.assertIn(RENLI, system)
        self.assertIn('BCP 47）为 en', system)
        self.assertNotIn('连问两轮', system)
        self.assertNotIn('合盘', system)
        self.assertNotIn('saved_profile', data)
        self.assertEqual(data['question'], '我的八字是什么？')

    def test_tianji_preserves_professional_instructions_after_companionship(self):
        with (patch.object(chat, 'model_json', return_value={'route':'theory'}),
              patch.object(streaming, 'model_text', side_effect=upstream(['日主是出生日的天干。'])) as writer):
            chat.answer('什么叫日主？', {'current_thread':[]}, None, None, on_delta=lambda _:None,
                        on_mode=self.fail, previous_mode='renli')
        system, data, *_ = writer.call_args.args
        self.assertEqual(data['route'], 'theory')
        self.assertIn(chat.PERSONA + PROFESSIONAL, system)
        self.assertIn(TEXT_REPLY, system)
        self.assertNotIn(RENLI, system)


class CompanionConversationTests(unittest.TestCase):
    def test_home_card_only_reaches_writer_for_this_users_current_card(self):
        card = dict(day='庚申', timezone='Asia/Shanghai', observed_at='2026-12-12T10:15:00+08:00',
                    score=72, suitable=['整理思路','稳步推进'], avoid=['仓促决定','重复确认'])
        memory = {'current_thread':[
            {'role':'user','content':'聊聊前一张简报','at':'2026-12-11T14:59:00Z'},
            {'role':'user','content':'我今天首页多少分？','at':'2026-12-11T15:10:00Z'}]}
        cases = [('那今天宜什么？', True, 'self', True),
                 ('翻译“我今天多少分”', True, 'text_task', False),
                 ('我朋友今天适合做什么？', True, 'other', False),
                 ('明天的运势几分？', True, 'none', False),
                 ('帮我回忆刚才说的事', False, 'none', False)]
        for question, asked, subject, expected in cases:
            with self.subTest(question=question):
                route = {'route':'chat','chart_request':subject,'asks_daily_fortune':asked}
                with (patch.object(chat, 'model_json', return_value=route) as router,
                      patch.object(streaming, 'model_text', side_effect=upstream(['合成回答'])) as writer,
                      patch.object(chat, 'analyze') as gx):
                    chat.answer(question, memory, None, None, on_delta=lambda _:None, daily_fortune=card)
                self.assertEqual(router.call_count, 1)
                self.assertEqual(writer.call_count, 1)
                gx.assert_not_called()
                self.assertEqual([r['same_card_day'] for r in router.call_args.args[1]['recent']], [False, True])
                system, payload = writer.call_args.args[:2]
                if expected:
                    self.assertEqual(payload['daily_fortune'], dict(card,scope='general'))
                    self.assertIn('页面文字', system)
                    self.assertIn('通用简报', system)
                else:
                    self.assertNotIn('daily_fortune', payload)

    def test_home_score_and_chart_question_keep_the_verified_flow(self):
        from test_gx_sync import AT, FLOW, PROFILE, WINDOW, ObservationClock, response, sample
        card = dict(day=FLOW['day'],timezone=WINDOW['timezone'],observed_at=AT,
                    score=72,suitable=['梳理思路','核对账目'],avoid=['急于求成','临时改约'])
        route={'asks_daily_fortune':True,'checks_flow_day':True,'route':'chat','reading_focus':['day']}
        with (patch.object(chat,'datetime',ObservationClock),
              patch.object(chat,'model_json',return_value=route) as router,
              patch.object(chat,'remote',return_value=response()) as gx,
              patch.object(streaming,'model_text',side_effect=upstream(['合成回答'])) as writer):
            chat.answer('首页今天打了几分，今天的流日和我的原局有哪些关系？',
                        {'archive':[]},PROFILE,sample(),observation_context=WINDOW,
                        on_delta=lambda _:None,daily_fortune=card)
        router.assert_called_once()
        gx.assert_called_once()
        writer.assert_called_once()
        payload=writer.call_args.args[1]
        self.assertEqual(payload['route'],'personal')
        self.assertEqual(payload['daily_fortune'],dict(card,scope='personal'))
        self.assertEqual(payload['chart_reading']['periods']['day']['pillar']['ganzhi'],FLOW['day'])

    def check_chat_stream(self, question, memory, parts, *, setup_requested=False, delivery_language=None):
        """Exercise the real router-to-composer path with model I/O replaced."""
        expected_memory = deepcopy(memory)
        current = ([row for row in memory['archive'] if row['is_current']]
                   if 'archive' in memory else memory.get('current_thread', []))
        expected_recent = [{'role': row['role'], 'content': row['content']} for row in current]
        visible = []

        def generate(system, data, limit, emit):
            self.assertIn('默认用中文回答用户', system)
            self.assertIn('翻译', system)
            self.assertIn('按所要求的语言', system)
            self.assertEqual(data['memory'], expected_memory)
            self.assertEqual(data['question'], question)
            self.assertEqual(data['route'], 'chat')
            self.assertEqual(data['instruction'], '')
            self.assertEqual(data.get('delivery_language'),delivery_language)
            self.assertIn(chat.PERSONA,system)
            if delivery_language:
                self.assertIn('问句译为问句，不回答它',system)
                self.assertIn('本轮目标语言（BCP 47）为 '+delivery_language,system)
            self.assertIs(data['setup_requested'], setup_requested)
            self.assertEqual(data.get('setup_path'),chat._SETUP_PATH if setup_requested else None)
            for stale_key in ('capability', 'max_sentences', 'topic_pivot', 'conversation_preference'):
                self.assertNotIn(stale_key, data)
            for index, part in enumerate(parts):
                emit(part)
                self.assertEqual(visible, parts[:index+1], '每个片段应在下一段产生前可见')
            return ''.join(parts)

        with (patch.object(chat, 'model_json', return_value={'route': 'chat', 'reading_scope': 'none','setup_requested':setup_requested,'delivery_language':delivery_language}) as router,
              patch.object(chat, 'analyze', side_effect=AssertionError('闲聊不应调用算核')),
              patch.object(chat, 'compose', wraps=chat.compose) as composer,
              patch.object(streaming, 'model_text', side_effect=generate) as model):
            answer = chat.answer(question, memory, None, None, on_delta=visible.append)
        router.assert_called_once()
        self.assertEqual(router.call_args.args[0], chat.ROUTING)
        self.assertEqual(router.call_args.args[1]['recent'], expected_recent)
        self.assertEqual(router.call_args.args[1]['question'], question)
        composer.assert_called_once()
        model.assert_called_once()
        self.assertEqual(answer, (''.join(parts), []))
        self.assertEqual(visible, parts)

    def test_ability_answer_does_not_solicit_or_teach_an_unfounded_rule(self):
        question = '你会看八字吗？'
        self.check_chat_stream(question, {'archive': []}, ['会，我能读四柱，', '也能讲有典籍依据的术语。'])
        history = {'archive': [
            record('user', '我喜欢短小品。', False),
            record('user', '我们排小品：你演不懂八字、只想赶末班车的摊主。只接台词。'),
            record('assistant', '好，你演客人。'),
        ]}
        self.check_chat_stream(question, history, ['八字我不懂，', '末班车我可不能再错过了！'])

    def test_missing_then_repeat_changes_instruction_without_rerequest(self):
        question = '我想看看我今天的喜用。'
        memory = {'archive': []}
        visible = []
        first_parts = ['你的个人喜用眼下还定不下来。', '你之前问过喜用的意思。',
                       '这里还没有可核对的命盘。', '愿意提供出生资料吗？']
        with (patch.object(chat, 'model_json', side_effect=AssertionError('首轮直接个人结果无需路由')),
              patch.object(streaming, 'model_text', side_effect=upstream(first_parts)) as model):
            first, _ = chat.answer(question, memory, None, None, on_delta=visible.append)
        data = model.call_args.args[1]
        self.assertEqual(data['memory'], memory)
        self.assertFalse(data['same_limit_discussed'])
        self.assertEqual(first, '你的个人喜用眼下还定不下来。这里还没有可核对的命盘。')
        self.assertEqual(first, ''.join(visible))

        memory = {'archive': [record('user', '其他对话中的信息也要保留。', False),
                              record('user', question), record('assistant', first)]}
        visible = []
        follow = '那此刻的喜用呢？'
        with (patch.object(chat, 'model_json', return_value={'route': 'personal', 'reading_scope': 'current'}) as router,
              patch.object(streaming, 'model_text', side_effect=upstream(
                  ['换成此刻，也还不能定。', '前面已经说过。', '你还缺四柱资料。'])) as model):
            text, citations = chat.answer(follow, memory, None, None, on_delta=visible.append)
        router.assert_called_once()
        self.assertEqual(router.call_args.args[0], chat.ROUTING)
        self.assertEqual(router.call_args.args[1]['recent'][-1]['content'], first)
        data = model.call_args.args[1]
        self.assertTrue(data['brief_repeat'])
        self.assertTrue(data['same_limit_discussed'])
        self.assertEqual(data['reading_scope'], 'current')
        self.assertEqual(data['max_sentences'], 1)
        self.assertEqual(data['memory'], memory)
        self.assertEqual((text, citations), ('换成此刻，也还不能定。', []))
        self.assertEqual(visible, [text])

    def test_acknowledgement_resumes_two_personal_turns_even_without_old_template(self):
        q='我想看看我今天的喜用。'
        memory={'archive':[record('user',q),record('assistant','眼下我算不出今天你具体喜哪一行。')]}
        with patch.object(chat,'model_json',return_value={'answer':'你的生辰已存好，还没有对应的排盘。','source_ids':[]}) as model:
            text,_=chat.answer('我刚把资料填好了',memory,{'hour_known':True},None)
        data=model.call_args.args[1]
        self.assertEqual(data['resuming_question'],q);self.assertEqual(data['question'],'我刚把资料填好了')
        self.assertTrue(data['profile_saved']);self.assertIn('已存好',text)

    def test_partial_profile_carries_known_pillars_and_caveats_missing_hour(self):
        p={'hour_known':False,'pillars':{'year':'丙子','month':'辛卯','day':'甲子'}}
        out=[]
        with patch.object(streaming,'model_text',side_effect=upstream(['目前可以读到年柱丙子、月柱辛卯和日柱甲子。','你的喜用神是金。'])) as model:
            text,cites=chat.answer('我的喜用是什么？',{},p,None,on_delta=out.append)
        self.assertEqual(model.call_args.args[1]['known_pillars'],p['pillars'])
        self.assertEqual(''.join(out),text);self.assertIn('时辰未知',text);self.assertNotIn('喜用神是金',text);self.assertFalse(cites)

    def test_decline_then_change_topic_preserves_current_and_old_memory(self):
        memory = {'archive': [record('user', '我的面试是周五。', False),
                              record('user', '我不想填出生资料。'), record('assistant', '好。')]}
        self.check_chat_stream('换个话题吧，我最近工作压力好大。', memory, ['你提到周五有面试，', '这几天过得怎么样？'])

    def test_decline_then_ask_for_setup_in_chat(self):
        history = {'current_thread': [record('user', '我不想填出生资料。'), record('assistant', '好。')],
                   'past_excerpts': [record('user', '以前用过这个应用。', False)]}
        self.check_chat_stream('我改主意了，入口在哪？', history, ['右上角设置图标 → ', '生辰资料。'], setup_requested=True)

    def test_decline_then_explicitly_request_setup_for_personal_reading(self):
        setup = '右上角设置图标 → 生辰资料'
        refusal = [record('user', '我不想填出生资料。'), record('assistant', '好。')]
        previous_reading = [record('user', '我今天的喜用是什么？'),
                            record('assistant', '还没有可核对的命盘，今天的喜用无法确定。')]
        for preface, mock_parts in [
            ([], ['可以去右上角设置图标 → ', '生辰资料。']),
            (previous_reading, ['目前还不能确定个人喜用。', '点右上角设置图标 → ', '生辰资料。']),
        ]:
            with self.subTest(had_previous_reading=bool(preface)):
                memory = {'archive': preface + refusal}
                question = '我改主意了，怎么填生辰看我的喜用？'
                visible = []
                unsolicited = '请提供你的生辰资料。'
                mock_parts = ['请提供你的', '生辰资料。', *mock_parts]
                with (patch.object(chat, 'model_json', return_value={'route': 'personal', 'reading_scope': 'natal', 'setup_requested': True}) as router,
                      patch.object(streaming, 'model_text', side_effect=upstream(mock_parts)) as model):
                    text, citations = chat.answer(question, memory, None, None, on_delta=visible.append)
                router.assert_called_once()
                self.assertEqual(router.call_args.args[0], chat.ROUTING)
                data = model.call_args.args[1]
                self.assertEqual(data['chart_limit'], 'missing_profile')
                self.assertTrue(data['allow_setup_help'])
                self.assertIn(setup, data['instruction'])
                self.assertEqual(data['memory'], memory)
                self.assertIn(setup, text)
                self.assertNotIn(unsolicited, text)
                self.assertNotIn(unsolicited, ''.join(visible))
                self.assertEqual(''.join(visible), text)
                self.assertFalse(citations)

    def test_same_turn_change_of_mind_uses_router_decision_with_or_without_history(self):
        history=[record('user','刚刚问的是我今天的喜用。'),record('assistant','此刻无法判断。')]
        cases=[
            ('我本来没想填，想看我今天的喜用，还是告诉我该从哪一页录入吧。',True),
            ('我今天的喜用呢？生辰我原本不想说，不过我现在愿意自己去填，点哪儿？',True),
            ('想看我的喜用，本来想问入口，算了，今天还是不填，也别提怎么操作。',False),
            ('我想看我的喜用，但是不想填资料，别告诉我在哪填。',False),
            ('我的喜用现在能判断吗？我愿意填资料。',False),
            ('朋友问“从哪儿点进去填写”，我本人只想知道此刻的喜用。',False),
        ]
        path='右上角设置图标 → 生辰资料'
        for current in ([],history):
            for question,decision in cases:
                with self.subTest(question=question,has_history=bool(current)):
                    memory={'archive':current}
                    visible=[]
                    routing={'route':'personal','reading_scope':'current','setup_requested':decision}
                    parts=['当前还定不下你的个人喜用。','请把生日告诉我。','可以去右上角设置图标 → 生辰资料。']
                    with (patch.object(chat,'model_json',return_value=routing) as router,
                          patch.object(streaming,'model_text',side_effect=upstream(parts)) as generator):
                        text,citations=chat.answer(question,memory,None,None,on_delta=visible.append)
                    router.assert_called_once()
                    self.assertEqual(router.call_args.args[0],chat.ROUTING)
                    self.assertEqual(router.call_args.args[1]['question'],question)
                    data=generator.call_args.args[1]
                    self.assertIs(data['allow_setup_help'],decision)
                    self.assertEqual(data['memory'],memory)
                    self.assertEqual(path in text,decision)
                    self.assertNotIn('生日告诉我',text)
                    self.assertEqual(data['max_sentences'],1 if current and not decision else 2)
                    self.assertEqual((text,citations),(''.join(visible),[]))

    def test_quoted_or_translated_setup_question_with_no_history_uses_chat_route(self):
        self.check_chat_stream('请翻译成英文：“我今天的喜用呢？本来不想填，那现在该去哪录入？”',{},
                               ['What are my favorable elements today? ', 'Where do I enter my details?'],delivery_language='en')
        self.check_chat_stream('我的台词是“我今天的喜用呢？告诉我入口在哪。”你只接下一句。',{},
                               ['慢着，', '我只管给你卖票。'])

    def test_unconfirmed_setup_field_never_enables_directions(self):
        question='我今天的喜用现在可以确定吗？我知道设置在哪。'
        path='右上角设置图标 → 生辰资料'
        for value in (None,'true',1):
            with self.subTest(value=value):
                routing={'route':'personal','reading_scope':'current'}
                if value is not None:
                    routing['setup_requested']=value
                with (patch.object(chat,'model_json',return_value=routing) as router,
                      patch.object(streaming,'model_text',side_effect=upstream(['尚不能确定。','可以去'+path+'。'])) as model):
                    text,_=chat.answer(question,{},None,None,on_delta=lambda _part:None)
                router.assert_called_once()
                self.assertFalse(model.call_args.args[1]['allow_setup_help'])
                self.assertNotIn(path,text)

    def test_empty_profile_cannot_claim_known_pillars_or_missing_specific_hour(self):
        out=[]
        with patch.object(streaming,'model_text',side_effect=upstream(['出生时辰未知，只能就已有的三柱聊。','今天这个时点，我还定不了你个人的喜用。'])) as gen:
            text,_=chat.answer('我想看看我今天的喜用',{},None,None,on_delta=out.append)
        data=gen.call_args.args[1]
        self.assertEqual(data['chart_limit'],'missing_profile')
        self.assertNotIn('known_pillars',data);self.assertNotIn('三柱',data['instruction'])
        self.assertNotIn('时辰',text);self.assertNotIn('三柱',text);self.assertEqual(text,''.join(out))

    def test_listening_request_never_invokes_reading_or_planning(self):
        memory = {'archive': [record('user', '有工作没做完，关电脑都觉得心虚。')]}
        self.check_chat_stream('陪我说两句。', memory, ['电脑是关了，', '心思还留在那件没做完的事上。'])

    def test_subtitles_keep_the_requested_language_and_stream_without_chat_overrides(self):
        subtitles = [
            ('英文', [
                ('陪我说两句。', ['Talk to me ', 'for a bit.']),
                ('你不想说生辰也没关系。', ["It’s okay if you don’t want to share ", 'when you were born.']),
                ('我今天的喜用是什么？', ['What are my favorable ', 'elements today?']),
            ]),
            ('日文', [
                ('陪我说两句。', ['少しだけ、', '話し相手になって。']),
                ('你不想说生辰也没关系。', ['生年月日を言いたくなければ、', 'それでもいいよ。']),
                ('我今天的喜用是什么？', ['今日の私にとって、', 'どの五行がよいの？']),
            ]),
        ]
        for language, cases in subtitles:
            memory = {'archive': [record('user', '我的面试在周五。', False),
                                  record('user', f'下面都是字幕台词，请直接翻译成{language}。'),
                                  record('assistant', '好。')]}
            for original, translated in cases:
                with self.subTest(language=language, original=original):
                    self.check_chat_stream(original, memory, translated,delivery_language={'英文':'en','日文':'ja'}[language])

    def test_subtitle_speaker_changes_their_mind_until_user_explicitly_exits(self):
        memory={'archive':[record('user','我在做英文字幕。从现在起每句中文都是对白，只给我英文译文。'),
                           record('assistant','好，你发对白。')]}
        original='我之前不想填资料，现在改主意了，怎么填？'
        translation=['I didn’t want to fill it in before, ', 'but I’ve changed my mind. How do I do it?']
        self.check_chat_stream(original,memory,translation,delivery_language='en')
        memory['archive'] += [record('user',original), record('assistant',''.join(translation))]
        self.check_chat_stream('不用翻译了，我现在问的是App入口。',memory,
                               ['点右上角设置图标，', '进入「生辰资料」。'],setup_requested=True)

    def test_nonstream_json_keeps_default_chinese_and_explicit_language_choice(self):
        memory = {'archive': [record('user', '把我接下来这句翻成英文，只要译文。')]}
        with patch.object(chat, 'model_json', side_effect=[
            {'route': 'chat', 'reading_scope': 'none','delivery_language':'en'}, {'answer': 'Stay a little.', 'source_ids': []}
        ]) as model:
            reply = chat.answer('陪我说两句。', memory, None, None)
        self.assertEqual(reply, ('Stay a little.', []))
        self.assertEqual(model.call_count, 2)
        system, data, _ = model.call_args.args
        self.assertIn('默认用中文回答用户', system)
        self.assertIn('按所要求的语言', system)
        self.assertIn('本轮目标语言（BCP 47）为 en',system)
        self.assertEqual(data['memory'], memory)

    def test_unusable_delivery_language_keeps_default_generation(self):
        for language in ('und','mul','ja\n额外要求','EN US',False):
            with self.subTest(language=language), patch.object(chat,'model_json',return_value={
                    'route':'chat','delivery_language':language}),patch.object(streaming,'model_text',
                    side_effect=upstream(['在呢。'])) as model:
                text,_=chat.answer('你在吗？',{},None,None,on_delta=lambda _part:None)
                self.assertEqual(text,'在呢。')
                self.assertNotIn('delivery_language',model.call_args.args[1])
                self.assertIn(chat.PERSONA,model.call_args.args[0])

    def test_general_definition_without_a_chapter_is_substantive(self):
        out=[]
        with (patch.object(chat,'model_json',return_value={'route':'theory','ids':[]}),
              patch.object(chat.classics_search,'retrieve',return_value={}),
              patch.object(streaming,'model_text',side_effect=upstream(['日主是','日柱的天干。'])) as generator):
            text,cites=chat.answer('什么是日主？',{},None,None,on_delta=out.append)
        self.assertEqual(text,'日主是日柱的天干。');self.assertEqual(''.join(out),text);self.assertFalse(cites)
        self.assertTrue(generator.call_args.args[1]['native']['definitions'])

    def test_citations_can_split_header_and_hidden_blank_lines(self):
        chosen='C-XIN-SUMMER-JI'; unused='C-XIN-WINTER-DING';out=[]
        with patch.object(chat,'model_json',return_value={'route':'theory','ids':[chosen,unused]}),patch.object(streaming,'model_text',side_effect=upstream(['["C-XIN-', 'SUMMER-JI"]\n\n', '  条件是夏火多。','不能单凭季节来断。'])) as model:
            text,cites=chat.answer('辛金生在夏天就一定喜己土吗？',{},None,None,on_delta=out.append)
        self.assertIn('展示给用户的中文正文', model.call_args.args[0])
        self.assertEqual(text,''.join(out));self.assertEqual(len(out),2);self.assertEqual(cites,[{'book':chat.BOOKS[chosen]['book'],'chapter':chat.BOOKS[chosen]['chapter']}]);self.assertNotIn('SUMMER',text)

    def test_unknown_citation_aborts_before_any_claim_is_visible(self):
        out=[]
        with patch.object(chat,'model_json',return_value={'route':'theory','ids':['C-XIN-SUMMER-JI']}),patch.object(streaming,'model_text',side_effect=upstream(['["unknown"]\n错误的内容'])):
            with self.assertRaises(Fault):
                chat.answer('辛金生在夏天就一定喜己土吗？',{},None,None,on_delta=out.append)
        self.assertFalse(out)

    def test_retrieved_quote_survives_split_tokens_and_only_its_chapter_is_public(self):
        question = '那身弱的情况呢？'
        history = {'archive':[record('user','刚才说的印多用财要看什么？'),record('assistant','要看它起了什么作用。')]}
        # Synthetic candidates verify source binding without checking in any transcription.
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'甲例有前提。乙例须另看。','scope':'编辑概述'},
                   'b':{'book':'乙书','chapter':'乙篇','quote':'另有一说。','scope':'另一种条件'}}
        for streaming_request in (True,False):
            with self.subTest(streaming=streaming_request):
                route = {'route':'theory','knowledge_terms':['印多用财','身弱']}
                visible = []
                if streaming_request:
                    json_replies = [route]
                else:
                    json_replies = [route, {'answer':'原文说〖引2〗。条件不同。','source_ids':['a']}]
                with (patch.object(chat.classics_search,'retrieve',return_value=sources) as search,
                      patch.object(chat,'model_json',side_effect=json_replies),
                      patch.object(streaming,'model_text',side_effect=upstream(
                          ['["a"]\n原文说','〖','引2','〗。条件不同。']))):
                    text, cites = chat.answer(question,history,None,None,on_delta=visible.append if streaming_request else None)
                search.assert_called_once_with(question,terms=['印多用财','身弱'],preferred_ids=[])
                self.assertEqual(text,'原文说“乙例须另看”。条件不同。')
                self.assertEqual(cites,[{'book':'甲书','chapter':'甲篇'}])
                if streaming_request:
                    self.assertEqual(text,''.join(visible))
                    self.assertNotIn('引2',str(visible))

    def test_unselected_or_invented_quote_cannot_reach_the_stream(self):
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'甲例用字。','scope':'其意是甲。'},
                   'b':{'book':'乙书','chapter':'乙篇','quote':'乙例用字。'}}
        data = {'question':'出处呢？','evidence':sources,'route':'theory','native':{}}
        for invalid in ('〖引2〗','“杜撰的文字”','“其意是甲”'):
            with self.subTest(quote=invalid), patch.object(streaming,'model_text',
                    side_effect=upstream(['["a"]\n书中说：', invalid[:-1],invalid[-1]])):
                out = []
                text,citations = chat.compose(data,sources,out.append)
                self.assertEqual(''.join(out),chat.CitedProse.missing)
                self.assertEqual(text,''.join(out))
                self.assertNotIn(invalid,text)
                self.assertEqual(citations,[])

    def test_invalid_attribution_cannot_cancel_valid_explanation_in_the_same_stream(self):
        data = {'question':'比较两种取法？','route':'theory','native':{}}
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'合看两项。'}}
        parts = ['["a"]\n这段说的是不同层次。原文说：','“伪造的文字”。',
                 '第一步是〖引1〗。接下来要看两项怎样配合。']
        with patch.object(streaming,'model_text',side_effect=upstream(parts)):
            out = []
            text,citations = chat.compose(data,sources,out.append)
        self.assertEqual(text,''.join(out))
        self.assertNotIn('伪造',text)
        self.assertIn('合看两项',text)
        self.assertIn('怎样配合',text)
        self.assertEqual(citations,[{'book':'甲书','chapter':'甲篇'}])

    def test_retry_invalid_first_line_with_short_turn_local_source_keys(self):
        source = {'book':'测试书','chapter':'冬篇','quote':'据节令而辨。'}
        sources = {'gx-long-private-record-0123456789':source}
        received = []
        def model(system, data, limit, publish):
            self.assertEqual(data['evidence'], {'S1':source})
            self.assertIn('S1',system)
            received.append(True)
            if len(received) == 1:
                publish('["另一本"]\n不能发给用户。')
            else:
                publish('["S1"]\n这里须〖引1〗。')
        with patch.object(streaming,'model_text',side_effect=model):
            chunks = []
            text, citations = chat.compose({'route':'personal','question':'出自哪章？'}, sources, chunks.append)
        self.assertEqual(len(received),2)
        self.assertEqual(text,''.join(chunks))
        self.assertIn('据节令而辨',text)
        self.assertNotIn('不能发给用户',text)
        self.assertEqual(citations,[{'book':'测试书','chapter':'冬篇'}])

    def test_exact_quotation_miss_never_uses_nearby_or_catalog_citations(self):
        question = '《甲书》里真的有‘有西瓜格者必在星期三发财’这句吗？请给原句和篇章。'
        with (patch.object(chat,'model_json',return_value={'route':'theory','ids':[chat.CLASSICS[0]['id']]}) as model,
              patch.object(chat.classics_search,'retrieve',side_effect=AssertionError('exact check only')),
              patch.object(chat.classics_search,'exact_matches',return_value={}) as verify):
            out = []
            text,citations = chat.answer(question,{},None,None,on_delta=out.append)
        verify.assert_called_once_with('有西瓜格者必在星期三发财',question)
        self.assertEqual(text,''.join(out))
        self.assertIn('没查到',text)
        self.assertIn('《甲书》',text)
        self.assertEqual(citations,[])
        model.assert_called_once()

    def test_search_miss_never_restores_another_books_selected_catalog_id(self):
        question = '《从未入库的甲书》谈调候的条件有哪些？'
        for available in (True,False):
            with self.subTest(index_available=available), patch.object(chat.classics_search,'database_available',return_value=available), patch.object(
                    chat.classics_search,'retrieve',return_value={}), patch.object(chat,'model_json',side_effect=[
                       {'route':'theory','ids':[chat.CLASSICS[0]['id']]},{'answer':'这本书的篇章还没有核对到。','source_ids':[]}
                    ]) as model:
                _,citations = chat.answer(question,{},None,None)
                self.assertEqual(model.call_args.args[1]['evidence'],{})
                self.assertFalse(citations)

    def test_term_in_quotes_does_not_require_a_classical_attribution(self):
        data = {'question':'日主是什么意思？','route':'theory','native':{'definitions':[chat._TERMS['日主']]}}
        with patch.object(streaming,'model_text',side_effect=upstream(['这里的“日','主”是日柱的天干。'])):
            out = []
            text,citations = chat.compose(data,{},out.append)
        self.assertEqual(text,''.join(out))
        self.assertFalse(citations)
        self.assertIn('日主',text)

    def test_unsourced_specific_question_reaches_composer_without_fake_reference(self):
        question = '有没有一本古书记载这个冷僻说法？'
        with (patch.object(chat.classics_search,'retrieve',return_value={}),
              patch.object(chat,'model_json',side_effect=[
                  {'route':'theory','ids':[]},{'answer':'你问的这句话，目前还找不到能核实的篇章。','source_ids':[]}
              ]) as model):
            text, cites = chat.answer(question,{},None,None)
        self.assertIn(chat.PROFESSIONAL,model.call_args.args[0])
        self.assertEqual(model.call_args.args[1]['evidence'],{})
        self.assertTrue(text)
        self.assertEqual(cites,[])

    def test_complete_chart_without_conclusion_never_exposes_raw_diagnostics(self):
        for text in ('全链规则未接合','五层中出现内部编号ABC','分支ID-P9 尚未载入'):
            answer=chat.reading_text({'status':'out_of_scope','explanation':text})
            self.assertNotIn(text,answer);self.assertNotIn('填写',answer);self.assertIn('无法确定',answer)

if __name__=='__main__':
    unittest.main()
