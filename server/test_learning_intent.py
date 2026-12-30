"""合成近似问句，单独回归意图，不加入学习实验室计分样本。"""
import unittest

import learning_intent


def action(question, history=()):
    return learning_intent.run(dict(question=question, history=list(history)), 1)['actual']['action']


class IntentTest(unittest.TestCase):
    def test_solo_chart_possessive_does_not_override_refusal_or_relay(self):
        self.assertEqual(action('室友说她先退出，按我一人的八字看看投资前景如何？'), 'personal')
        self.assertEqual(action('室友说她先退出，按我一个人的盘看开店怎么样？'), 'personal')
        self.assertEqual(action('别用我一个人的盘看开店怎么样。'), 'chat')
        self.assertEqual(action('室友说“按我一个人的盘看开店怎么样”，我只是转述。'), 'chat')

    def test_reported_birth_record_and_actual_subject(self):
        report = '爸爸说我的出生时间在上午，'
        other = learning_intent.run(dict(question=report + '我想问姐姐明年的运势，特别是工作。'), 1)
        self.assertEqual(other['actual']['action'], 'personal')
        self.assertIn('姐姐', other['trace'][-1]['detail'])
        self.assertIn('姐姐明年的运势', other['output'])
        self.assertIn('不代入你的生辰', other['output'])
        self.assertNotIn('还缺', other['output'])
        self.assertEqual(action(report + '我想问我自己明年的运势。'), 'personal')
        self.assertEqual(action(report + '明年我的运势如何？'), 'personal')
        self.assertEqual(action('姐姐说“我想问明年的事业运”，我只是转述。'), 'chat')
        self.assertEqual(action('同事说我明年会转运，帮我对照自己的命盘核实一下。'), 'personal')

    def test_paperwork_as_background_or_request(self):
        result = learning_intent.run(dict(question='昨天我整理好了清单，帮我按八字看看下个月的工作运。'), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('下个月的工作运', result['output'])
        self.assertEqual(action('请把下个月的工作运整理成一份清单。'), 'chat')
        self.assertEqual(action('我已经整理好资料了，请帮我把两个人的生辰写入表格。'), 'chat')

    def test_profile_lookup_keeps_all_requested_fields(self):
        result = learning_intent.run(dict(question='请核对档案里保存的出生时辰、出生城市和时区，不查生日。'), 1)
        self.assertEqual(result['actual']['action'], 'profile')
        for text in (result['output'], result['trace'][-1]['detail']):
            for field in ('出生时辰', '出生城市', '时区'):
                self.assertIn(field, text)
            self.assertNotIn('生日', text)

    def test_theory_scope_and_reference(self):
        result = learning_intent.run(dict(question='四柱中的年柱和日柱有何不同？'), 1)
        self.assertIn('年柱和日柱', result['output'])
        self.assertNotIn('四柱', result['output'])
        term = learning_intent.run(dict(question='同事提到的“身弱”是体质差的意思吗？我想了解这个命理术语。'), 1)
        self.assertIn('身弱', term['trace'][-1]['detail'])
        history = ['只谈概念，什么是大运？先别代入本人。', '好。']
        result = learning_intent.run(dict(question='它和流年有什么联系？举一个虚构的例子。', history=history), 1)
        self.assertEqual(result['actual']['action'], 'theory')
        self.assertIn('大运和流年', result['output'])
        self.assertIn('虚构', result['output'])
        self.assertEqual(action('不举例了，按我的命盘看财运。', history), 'personal')

    def test_pair_switch_and_short_followup(self):
        self.assertEqual(action('先别单看他，拿我俩的生辰对照一下，谁更包容谁？'), 'pair')
        self.assertEqual(action('帮我把我和他的八字放到一个表格里。'), 'chat')
        history = ['我希望跟朋友搭档。', '是聊工作还是看八字呢？', '按八字看吧。', '好。']
        self.assertEqual(action('我们俩在一起做事，到底搭不搭？', history), 'pair')
        self.assertEqual(action('看看我们俩这两件衣服配不配？', history), 'chat')
        self.assertEqual(action('怎么跟搭档商量开业的预算？', history), 'chat')

    def test_unresolved_choice_and_prospect(self):
        choices = ['我两个姐姐都想转行，资料有两份。', '你想先了解哪一位？']
        self.assertEqual(action('她年底回老家合适吗？', choices), 'clarify')
        self.assertEqual(action('她明年报考要先准备哪些材料？', choices), 'chat')
        history = ['按我的八字看看明年事业运吧。', '打算继续做吗？']
        self.assertEqual(action('想接着干这一行，我明年还有前途吗？', history), 'personal')
        self.assertEqual(action('明年还有没有年假，如何查询？', history), 'chat')

    def test_postponement_scope(self):
        result = learning_intent.run(dict(question='现在先看我下个月的工作运，辞职的事晚点再聊。'), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('下个月的工作运', result['output'])
        self.assertEqual(action('我的工作运过会儿再说，先帮我起草调岗申请。'), 'chat')
        self.assertEqual(action('我不想看我的工作运。'), 'chat')

    def test_term_target_in_trace_and_output(self):
        for question, terms in [
            ('同学说的“伤官见官”，这里的“见”到底是什么意思？', ('伤官见官', '“见”')),
            ('看书时见到一个词，七政四余是啥意思呀？', ('七政四余',)),
            ('刚才讲了偏印，真太阳时到底是什么意思？', ('真太阳时',)),
            ('风水里说的“门冲”是什么意思？', ('门冲',)),
            ('刚才聊的是八字。现在只问概念，正印和偏印究竟差在哪？', ('正印', '偏印')),
        ]:
            result = learning_intent.run(dict(question=question), 1)
            self.assertEqual(result['actual']['action'], 'theory')
            for term in terms:
                self.assertIn(term, result['output'])
                self.assertIn(term, result['trace'][-1]['detail'])
        self.assertEqual(action('同学问“官印相生是什么意思”，我只转达原话。'), 'chat')

    def test_pair_followup_or_daily_advice(self):
        history = ['我跟搭档合个盘，想看看一起做事合不合拍。', '说说你们如何分工。']
        self.assertEqual(action('反过来呢，她跟我做事会不会有压力？', history), 'pair')
        self.assertEqual(action('她跟我合伙，如何沟通？只说现实建议。', history), 'chat')
        self.assertEqual(action('不看个人的财运，只合一合我俩的八字。'), 'pair')
        self.assertEqual(action('帮她看看什么时候能遇到正缘。'), 'clarify')
        self.assertEqual(action('我妹妹让我替她问一下事业运。'), 'personal')

    def test_edit_field_and_untouched_field(self):
        result = learning_intent.run(dict(question='出生时间填成了凌晨两点，请换成上午八点，生日不要动。'), 1)
        self.assertEqual(result['actual']['action'], 'profile')
        self.assertIn('出生时间', result['output'])
        self.assertNotIn('生日', result['output'])
        self.assertEqual(action('把我的出生地改成北京。算了，不用改了。'), 'chat')

    def test_commercial_layout_goal(self):
        result = learning_intent.run(dict(question='店里收银柜放哪边比较招财？'), 1)
        self.assertEqual(result['actual']['action'], 'feng_shui')
        self.assertIn('收银柜', result['output'])
        self.assertEqual(action('收银柜摆哪方便排队？不用讲风水。'), 'chat')

    def test_birthday_background_or_saved_date(self):
        self.assertEqual(action('我生日到了，帮我看看接下来这一年。'), 'personal')
        self.assertEqual(action('我在资料里留的生日对吗'), 'profile')

    def test_profile_request_or_discussion(self):
        self.assertEqual(action('把我档案里的性别换成女。'), 'profile')
        self.assertEqual(action('我想更正出生地，入口在哪？'), 'chat')
        self.assertEqual(action('我昨天已经把生日改成了7月6号。'), 'chat')
        self.assertEqual(action('把她的出生地改成沧州。'), 'chat')
        self.assertEqual(action('帮我把“更新出生地”这条提示改成英文。'), 'chat')
        self.assertEqual(action('我过生日，帮我把订餐时间改成晚上。'), 'chat')
        self.assertEqual(action('我把生日礼物换成书，你觉得怎么样？'), 'chat')

    def test_example_or_current_request(self):
        self.assertEqual(action('我只是举个例子，比如你按我的八字算算财运。'), 'chat')
        self.assertEqual(action('我刚才只是引用别人的问题。请结合我本人的命盘，看看明年事业运。'), 'personal')
        self.assertEqual(action('刚才那只是引用，别看我的八字，陪我聊会儿。'), 'chat')
        self.assertEqual(action('只是拿我的八字打个比方，讲讲什么是食神。'), 'theory')

    def test_single_pronoun_needs_one_person(self):
        history = ['先把姐姐和妹妹的两份资料列出来，我再选。', '想看谁？']
        self.assertEqual(action('那她的工作运呢？', history), 'clarify')
        self.assertEqual(action('请比较两人的合盘。', history), 'pair')
        self.assertEqual(action('帮我翻译“她今年运势如何？”', history), 'chat')
        self.assertEqual(action('那她的工作运呢？', history + ['我只看妹妹的。', '好。']), 'personal')

    def test_lost_subject_or_explicit_restart(self):
        history = ['我妹妹想问今年收入。', '可以。'] + ['外面天气不错。', '是啊。'] * 7
        self.assertEqual(action('回到之前的事业运，那下个月呢？', history), 'clarify')
        self.assertEqual(action('只看我自己的财运，我明年怎么样？', history), 'personal')

    def test_period_inherits_the_request_and_its_owner(self):
        for person, expected in [('我', 'personal'), ('我姐姐', 'personal')]:
            earlier = [f'看看{person}今年的工作运。', '先聊今年。']
            self.assertEqual(action('那明年呢？', earlier), expected)
        self.assertEqual(action('那明年呢？', ['今年休几天年假？', '我来算。']), 'chat')

    def test_request_survives_a_detail_but_not_a_stop(self):
        earlier = ['从我的命盘看看什么时间适合独立执业？', '做什么行业？', '我指做翻译。', '好。']
        self.assertEqual(action('那我年底出去做，是个好时机吗？', earlier), 'personal')
        self.assertEqual(action('那我年底出去做，是个好时机吗？', earlier + ['先不看了。', '好。']), 'chat')
        self.assertEqual(action('我年底出去做，如何准备？', earlier), 'chat')

    def test_task_subject_and_question_form(self):
        self.assertEqual(action('我今年贵人运强不强啊'), 'personal')
        self.assertEqual(action('我姐姐今年贵人运强不强啊'), 'personal')
        self.assertEqual(action('我明年带徒弟，按我的八字看工作。'), 'personal')
        self.assertEqual(action('书上说的“失令”，是不是只看月份？'), 'theory')
        self.assertEqual(action('请把我的资料里的出生地改成绍兴，已经问过爸爸了。'), 'profile')
        self.assertEqual(action('请把我爸爸的出生地改成绍兴。'), 'chat')

    def test_title_and_personal_activity_are_distinct(self):
        for title in ('师兄', '师姐', '干爸', '继母', '岳母', '外公'):
            self.assertEqual(action(f'请看看我{title}下个月的财运如何？'), 'personal')
        self.assertEqual(action('请看看我自己下个月的财运如何？'), 'personal')

    def test_third_party_request_does_not_use_the_account(self):
        for question, expected, people in [
            ('帮忙看看我哥财运如何，别动我的命盘。', 'personal', '哥哥'),
            ('姐姐托我问她和姐夫的命盘合不合？', 'pair', '姐姐和姐夫'),
            ('我妹妹托我问她的桃花运。', 'personal', '妹妹'),
        ]:
            with self.subTest(question=question):
                result = learning_intent.run(dict(question=question), 1)
                self.assertEqual(result['actual']['action'], expected)
                self.assertIn(people, result['output'])
                self.assertIn('不代入你的生辰', result['output'])
                self.assertIn('不读取本人', result['trace'][-1]['detail'])
        for q in ['哥哥财运不顺，怎么鼓励他？', '妹妹问我今年桃花运如何，我只是转述。',
                  '帮我把姐姐的事业运问题翻译成英语。', '请替哥哥更正出生地。']:
            self.assertEqual(action(q), 'chat')

    def test_term_and_topic_are_distinct(self):
        result = learning_intent.run(dict(question='合婚中的六合用白话怎么讲？'), 1)
        self.assertEqual(result['actual']['action'], 'theory')
        self.assertIn('「六合」', result['output'])

    def test_named_and_ambiguous_reading_subject(self):
        previous = ['先看看我自己的工作运。', '好。']
        for q in ('我想了解陈女士下个月的事业运。', '请看看陈女士下个月的事业运。'):
            result = learning_intent.run(dict(question=q, history=previous), 1)
            self.assertEqual(result['actual']['action'], 'personal')
            self.assertIn('陈女士', result['output'])
            self.assertIn('不代入你的生辰', result['output'])
        self.assertEqual(action('帮我看这位下个月的财运。', previous), 'clarify')
        self.assertEqual(action('陈女士问我今年运势如何，我只是转述。'), 'chat')

    def test_look_up_or_use_a_birth_record(self):
        self.assertEqual(action('我档案里登记的出生时刻是几点几分？'), 'profile')
        for text in ('结合个人档案的生日谈谈我的职业方向。', '用我资料里的生辰看看我事业如何？'):
            self.assertEqual(action(text), 'personal')
        result = learning_intent.run(dict(question='我生在厦门，档案里填成福州了，帮我改下。'), 1)
        self.assertIn('出生地', result['output'])

    def test_comparison_and_pair_reading_are_distinct(self):
        terms = ['刚才聊的是正财和偏财。', '明白。']
        result = learning_intent.run(dict(question='这两个词的区别是什么？', history=terms), 1)
        self.assertEqual(result['actual']['action'], 'theory')
        self.assertIn('正财和偏财', result['output'])
        self.assertEqual(action('把我和鼓手的八字合着看，分析矛盾。'), 'pair')
        self.assertEqual(action('把妹妹和小唐的八字合着看。'), 'pair')
        self.assertEqual(action('合盘这个词是什么含义？'), 'theory')

    def test_quoted_question_is_material_only_for_writing(self):
        quote = '“正财和偏财是什么意思？”'
        self.assertEqual(action('请替我润色这句' + quote), 'chat')
        self.assertEqual(action(quote + '麻烦给我解释一下。'), 'theory')

    def test_requested_operation_on_birth_fields(self):
        self.assertEqual(action('我在这里登记的出生城市，具体是哪座？'), 'profile')
        self.assertEqual(action('排日柱为何需要出生地？'), 'theory')
        self.assertEqual(action('把兄弟俩的命盘放在一起解读，能不能合伙？'), 'pair')
        self.assertEqual(action('我家门口的水景对纳气有帮助吗？'), 'feng_shui')

    def test_selected_calendar_and_calendar_concept(self):
        self.assertEqual(action('我填生日时选的是公历还是农历？'), 'profile')
        self.assertEqual(action('能说说阴历和阳历的区别吗？'), 'theory')
        self.assertEqual(action('麻烦解释一下天乙贵人这个词。'), 'theory')

    def test_beneficiary_in_a_specialized_outlook(self):
        result = learning_intent.run(dict(question='替那位队员看下个月的出行运。'), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('队员', result['output'])

    def test_edit_operation_and_target_stay_together(self):
        clear = learning_intent.run(dict(question='我录错了出生城市，麻烦把这一项清空。'), 1)
        self.assertEqual(clear['actual']['action'], 'profile')
        self.assertIn('清除档案中的「出生城市」', clear['output'])
        self.assertIn('清除「出生城市」', clear['trace'][-1]['detail'])
        edit = learning_intent.run(dict(question='不用删除生日，把出生地改成广州。'), 1)
        self.assertIn('「出生地」的新值', edit['output'])
        for q in ('怎么清空我的出生地？', '弟弟的时辰不对，帮我清空这一栏。'):
            self.assertEqual(action(q), 'chat')

    def test_reported_opinion_is_not_the_owner(self):
        result = learning_intent.run(dict(question='姐姐说我运气不太行，再替我看看我本月的财运吧。'), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('本人本月的财运', result['output'])

    def test_explanation_and_practical_request(self):
        result = learning_intent.run(dict(question='在命理书上看到七政，这个词是什么意思？'), 1)
        self.assertEqual(result['actual']['action'], 'theory')
        self.assertIn('七政', result['output'])
        self.assertEqual(action('厅里窗帘朝北，平时洗涤有什么讲究？'), 'chat')
        self.assertEqual(action('我下周要考级，别预测运势，帮我做个练习计划。'), 'chat')

    def test_pause_keeps_the_active_request_and_its_limits(self):
        prefix = '门店的风水最近让人担心，先不讲上个话题，'
        self.assertEqual(action(prefix + '后院工具怎么收拾？'), 'chat')
        self.assertEqual(action(prefix + '结合我的八字看看我的财运。'), 'personal')
        self.assertEqual(action('别用我的档案。上件事先搁置，用我的生辰算一下今年财运。'), 'chat')
        self.assertEqual(action('我和同学不合盘了，只看我自己的演出运。'), 'personal')

    def test_dropped_translation_keeps_the_term(self):
        result = learning_intent.run(dict(question='“伤官见官”这句旁白不用翻译了，能解释这个术语的意思吗？'), 1)
        self.assertEqual(result['actual']['action'], 'theory')
        self.assertIn('伤官见官', result['output'])
        explicit = learning_intent.run(dict(question='读到合婚的内容，能解释一下六冲这个词吗？'), 1)
        self.assertIn('六冲', explicit['output'])
        self.assertEqual(action('把“伤官见官”这句旁白翻译成英文。'), 'chat')

    def test_selecting_one_of_two_people(self):
        history = ['小姜和小林都想问今年创业顺不顺。', '两个人先看哪一位？']
        self.assertEqual(action('先讲她吧，她明年做外贸顺不顺？', history), 'clarify')
        self.assertEqual(action('先按她的八字聊聊创业。', history), 'clarify')
        self.assertEqual(action('先别看她的盘，陪我聊两句。', history), 'chat')
        selected = learning_intent.run(dict(question='先看小姜吧，她明年做外贸顺不顺？', history=history), 1)
        self.assertEqual(selected['actual']['action'], 'personal')
        self.assertIn('小姜', selected['output'])
        self.assertNotIn('小林', selected['output'])

    def test_profile_as_source_readback_or_missing_input(self):
        self.assertEqual(action('把我档案里的月柱照原样念出来。'), 'profile')
        self.assertEqual(action('用我档案的出生时间排一下我的月柱。'), 'personal')
        reason = learning_intent.run(dict(question='为什么八字里时辰会影响时柱？不分析我的盘。'), 1)
        self.assertEqual(reason['actual']['action'], 'theory')
        self.assertIn('时辰会影响时柱', reason['output'])
        result = learning_intent.run(dict(question='我没记住自己的出生时间，能凭现有资料推个时柱吗？'), 1)
        self.assertIn('时柱未知', result['output'])

    def test_people_in_background_and_joint_sources(self):
        result = learning_intent.run(dict(question='同事想让我去开店，按我的八字看看我适合做这行吗？'), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('本人', result['output'])
        self.assertEqual(action('结合双方的八字分析我俩是否能互补？'), 'pair')

    def test_check_entered_value_not_instructions(self):
        self.assertEqual(action('预备填写出生地，怎么填比较好？'), 'chat')
        recorded = learning_intent.run(dict(question='请问我存的出生地当时是怎么填的？'), 1)
        self.assertEqual(recorded['actual']['action'], 'profile')
        self.assertIn('出生地', recorded['output'])
        self.assertEqual(action('给妹妹填表，我忘了她的出生时间当时怎么填的。'), 'chat')
        correction = learning_intent.run(dict(question='我当时有没有选择闰月？不是查生日。'), 1)
        self.assertIn('闰月', correction['output'])
        self.assertNotIn('生日', correction['output'])

    def test_calculation_after_dropping_a_lookup(self):
        task = '照我登记的生辰帮我排一下月柱。'
        result = learning_intent.run(dict(question='出生地不用查了，' + task), 1)
        self.assertEqual(result['actual']['action'], 'personal')
        self.assertIn('月柱', result['output'])
        self.assertNotIn('出生地', result['output'])
        self.assertEqual(action('不用读我的档案，' + task), 'chat')

    def test_terms_absent_from_the_dictionary(self):
        for q, term in [('书里提到风水里的玄关，能用通俗的话说说这个词吗？', '玄关'),
                        ('解释一下风水书里讲的“水口”是什么。', '水口')]:
            response = learning_intent.run(dict(question=q), 1)
            self.assertEqual(response['actual']['action'], 'theory')
            self.assertIn('「' + term + '」', response['output'])
        self.assertEqual(action('不解释“纳气”了，我的门口要怎么布置才合风水？'), 'feng_shui')

    def test_birth_record_as_basis_in_either_order(self):
        for q in ('按我填的农历生日，算一下我的月柱。', '我想知道月柱，按我填的农历生日算。'):
            result = learning_intent.run(dict(question=q), 1)
            self.assertEqual(result['actual']['action'], 'personal')
            self.assertIn('月柱', result['output'])
        self.assertEqual(action('按我存的生辰看看，不算日柱，只核对出生地。'), 'profile')

    def test_pending_selection_carries_the_reading_goal(self):
        prior = ['表姐和堂姐都想看看事业运。', '你想先看谁？']
        self.assertEqual(action('先帮她看一下，面试有机会吗？', prior), 'clarify')
        self.assertEqual(action('先帮堂姐看一下，面试有机会吗？', prior), 'personal')
        self.assertEqual(action('先帮她看一下，面试有机会吗？'), 'chat')
