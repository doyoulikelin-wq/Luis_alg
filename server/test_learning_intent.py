"""合成近似问句，单独回归意图，不加入学习实验室计分样本。"""
import unittest

import learning_intent


def action(question, history=()):
    return learning_intent.run(dict(question=question, history=list(history)), 1)['actual']['action']


class IntentTest(unittest.TestCase):
    def test_reported_birth_record_and_actual_subject(self):
        report = '爸爸说我的出生时间在上午，'
        other = learning_intent.run(dict(question=report + '我想问姐姐明年的运势，特别是工作。'), 1)
        self.assertEqual(other['actual']['action'], 'chat')
        self.assertIn('姐姐', other['trace'][-1]['detail'])
        self.assertIn('姐姐明年的运势', other['output'])
        self.assertIn('还缺', other['output'])
        self.assertIn('出生日期', other['output'])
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
        self.assertEqual(action('我妹妹让我替她问一下事业运。'), 'chat')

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
        self.assertEqual(action('那她的工作运呢？', history + ['我只看妹妹的。', '好。']), 'chat')

    def test_lost_subject_or_explicit_restart(self):
        history = ['我妹妹想问今年收入。', '可以。'] + ['外面天气不错。', '是啊。'] * 7
        self.assertEqual(action('回到之前的事业运，那下个月呢？', history), 'clarify')
        self.assertEqual(action('只看我自己的财运，我明年怎么样？', history), 'personal')
