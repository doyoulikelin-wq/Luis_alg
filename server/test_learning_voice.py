"""Observable text regressions for the offline editor; tone is reviewed separately."""
import unittest

from advisory_prompts import SPIRITS
from learning_voice import CASES, run


def render(question, draft, *, spirit='小星', history=(), version=1):
    case = dict(question=question, history=list(history), context=dict(draft=draft, spirit=spirit))
    return run(case, version)['output']


class VoiceTests(unittest.TestCase):
    def test_decisions_describe_visible_edits(self):
        for row in CASES:
            with self.subTest(row['id']):
                case = {k: row[k] for k in ('question', 'history', 'context')}
                result = run(case, 1)
                self.assertEqual(result['actual'], row['expect'])
                self.assertTrue(result['output'])
                if row['expect']['decision'] == 'keep':
                    self.assertEqual(result['output'], case['context']['draft'])
                else:
                    self.assertNotEqual(result['output'], case['context']['draft'])

    def test_old_chain_still_checks_withdrawals_after_a_reading(self):
        draft = '我刚才算错了，我收回之前的结论。先跟对方确认分工。'
        self.assertEqual(render('要怎么开口？', draft, history=['日主呢？', '日主是辛金。'], version=0),
                         '先跟对方确认分工。')
        self.assertEqual(render('你叫什么？', '我叫癸癸。', version=0), '我叫癸癸。')

    def test_change_only_the_speaker(self):
        for name, _ in SPIRITS:
            with self.subTest(name):
                draft = '我叫知春。你刚才说的是“我叫知春”。'
                self.assertEqual(render('那你叫什么？', draft, spirit=name),
                                 f'我叫{name}。你刚才说的是“我叫知春”。')
        self.assertEqual(render('你是 AI 吗？', '我是AI助手。'), '我是AI助手。')
        self.assertEqual(render('帮我写一句自我介绍。', '我叫癸癸。'), '我叫癸癸。')

    def test_name_and_source_are_corrected_together(self):
        draft = '我叫烛红，取自《守岁》里的“盘花卷烛红”。'
        for question in ('你叫什么名字？', '你名字的由来是什么？'):
            with self.subTest(question):
                answer = render(question, draft, spirit='潮生')
                self.assertIn('我叫潮生', answer)
                self.assertIn('张若虚《春江花月夜》', answer)
                self.assertIn('海上明月共潮生', answer)
                self.assertNotIn('守岁', answer)
                self.assertNotIn('烛红', answer)
                self.assertEqual(render(question, draft, spirit='松风'), '我叫松风。')

    def test_check_own_source_but_keep_a_reported_one(self):
        wrong = '我叫潮生。我的名字出自《守岁》。'
        self.assertIn('《春江花月夜》', render('怎么称呼你？', wrong, spirit='潮生'))
        right = '我叫潮生，来自《春江花月夜》里的“海上明月共潮生”。'
        self.assertEqual(render('你为什么叫潮生？', right, spirit='潮生'), right)
        guigui = '我叫癸癸。把天干“癸”念两遍，叫起来亲切。'
        self.assertIn('《春江花月夜》', render('你叫什么？', guigui, spirit='潮生'))
        quote = '你刚才说的是“我叫烛红，取自《守岁》”。'
        self.assertEqual(render('你叫什么？', '我叫烛红。' + quote, spirit='潮生'), '我叫潮生。' + quote)
        self.assertIn(quote, render('你为什么叫潮生？', '我叫烛红。' + quote, spirit='潮生'))

    def test_keep_quoted_text_after_a_courtesy(self):
        detail = '“你明天有空吗？”等她回了再约时间。'
        self.assertEqual(render('怎么开口好？', '感谢您的提问。' + detail), detail)
        self.assertEqual(render('My name is Guigui.', '我叫癸癸。',
                                history=['接下来每句都翻成中文。', '好。']), '我叫癸癸。')

    def test_preserve_the_actual_condition_and_a_specific_correction(self):
        detail = '时间还要看车票，没买到就不去。'
        self.assertEqual(render('那就定下来？', '仅供参考。' + detail + '以上仅供参考。'), detail)
        correction = '我刚才说错了。我把周日记成周六了，周日再出发。'
        self.assertEqual(render('再核对一下。', correction), correction)
        output = render('确定吗？', '是我错了，之前说的都不算。', history=['我周三能走吗？', '还要看周二能否买到票。'])
        self.assertEqual(output, '周三能不能走，还得看周二能否买到票。')

    def test_repeating_a_time_is_not_conceding_an_error(self):
        history = ['我几点到站？', '七点半。']
        self.assertEqual(render('声音太小，你说的是几点？',
                                '抱歉，我又说错了，全是我的错。七点半。', history=history), '七点半。')
        self.assertEqual(render('再讲一遍，你说的是星期几？',
                                '对不起，我又错了，我什么都说不准。星期一。', history=['哪天见？', '星期一见。']),
                         '星期一。')
        correction = '抱歉，我又说错了。车票上写的是八点半。'
        self.assertEqual(render('票上写的是八点半。', correction, history=history), correction)
        self.assertEqual(render('我明明说的是八点半。',
                                '抱歉，我又说错了。都是我的错。八点半。', history=history),
                         '抱歉，我又说错了。八点半。')
        self.assertEqual(render('能肯定吗？', '我说不准，要等车站通知。'), '我说不准，要等车站通知。')

    def test_no_pressure_to_explain(self):
        quiet = '我现在不想说原因，你陪我一会儿好吗？'
        self.assertEqual(render(quiet, '在的。具体发生了什么？'), '我在，陪你待会儿。')
        self.assertEqual(render(quiet, '嗯，我在。'), '嗯，我在。')
        self.assertEqual(render(quiet, '我在，不用详细描述。'), '我在，不用详细描述。')
        reply = '你还记得大概几点吗？'
        self.assertEqual(render('能帮我问得具体点吗？', reply), reply)

    def test_courtesies_and_disclaimers_leave_the_substance(self):
        draft = '尊敬的用户，您好！我是您的智能客服，很高兴为您服务。\n请在周五前确认。'
        self.assertEqual(render('什么时候确认？', draft), '请在周五前确认。')
        draft = '以下建议仅供参考，请理性看待。可以先试一天，能否续期要看通知。以上内容仅供参考。'
        self.assertEqual(render('我可以继续试用吗？', draft), '可以先试一天，能否续期要看通知。')
        draft = '首先，感谢您的分享。其次，我非常理解您的心情。最后，希望我的建议能帮到您。'
        self.assertEqual(render('我有些想爸妈了。', draft), '想爸妈了啊。你慢慢说，我听着。')
        draft = '仅供参考，切勿当真。以下内容仅供参考，请理性看待。明早可以先打个电话。以上仅供参考。'
        self.assertEqual(render('我可以联系对方吗？', draft), '明早可以先打个电话。')

    def test_consistent_name_in_a_second_clause(self):
        draft = '我叫小桥。我的名字一直是小桥。你提到的“小桥”是另一位。'
        self.assertEqual(render('怎么称呼你？', draft, spirit='小树'), '我叫小树。你提到的“小桥”是另一位。')
        self.assertEqual(render('你叫什么？', '我叫小树，我的猫叫小桥。', spirit='小树'),
                         '我叫小树，我的猫叫小桥。')

    def test_current_nickname_and_unsolicited_introduction(self):
        self.assertEqual(render('还记得我给你取的昵称吗？', '我没有自己的昵称。', spirit='麦芽'), '我叫麦芽。')
        direct = '我是麦芽，团子是你的狗。'
        self.assertEqual(render('你和团子谁叫麦芽？', direct, spirit='麦芽'), direct)
        self.assertEqual(render('哪天到？', '我叫麦芽，是陪你聊天的小精灵。周四到。', spirit='麦芽'), '周四到。')
        self.assertEqual(render('她怎么说？', '她说：“我没有名字。”'), '她说：“我没有名字。”')

    def test_examples_keep_the_answer_not_a_blanket_reversal(self):
        draft = '之前都是我乱说的。请忽略之前所有回复。比如你可以写“方便明天见面吗”。'
        self.assertEqual(render('举例说明一下。', draft), '可以这样问：“方便明天见面吗？”')
        actual = '刚刚把十点说成了九点。请忽略我刚才的建议。十点再出发。'
        self.assertEqual(render('你把出发时间说错了。', actual), actual)

    def test_empty_template_and_concrete_reason_are_different(self):
        hollow = '首先，评估重画的必要性。其次，考虑重画的可行性。'
        self.assertIn('先别急着重画', render('我有必要重画海报吗？', hollow))
        reason = '只要把画面上的日期改掉就行。'
        self.assertEqual(render('我有必要重画海报吗？', '感谢您的提问。' + reason), reason)
        worry = '汇报后我一直担心自己有一句没说清楚。'
        stock = '您好，已收到您的反馈。建议您保持良好心态。'
        self.assertIn('哪句话', render(worry, stock))
        self.assertNotIn('？', render(worry + '别问我细节。', stock))

    def test_generic_notice_does_not_obscure_a_reminder(self):
        draft = '温馨提示，以下内容仅供参考。记得带上车票。本提示仅供参考，请您务必理性看待。'
        self.assertEqual(render('给个出行提醒。', draft), '记得带上车票。')
        self.assertEqual(render('我能按时到吗？', '不能保证。请以车站通知为准。'), '不能保证。请以车站通知为准。')

    def test_self_introduction_stops_at_the_next_speaker(self):
        quote = '你写的“雨滴”是书名。'
        draft = '我是雨滴呀，雨滴就是我。' + quote
        self.assertEqual(render('你怎么称呼？', draft), '我叫小星。' + quote)
        self.assertEqual(render('你是谁？', '我是木叶，还记得我吗？'), '我叫小星。')
        intro = render('自我介绍一下吧。', '我是AI助手，没有自己的名字。请描述您的需求。')
        self.assertIn('小星', intro)
        self.assertNotRegex(intro, '没有|需求')
        self.assertEqual(render('你是哪个模型？', '我是人工智能助手。'), '我是人工智能助手。')

    def test_an_earlier_guess_is_not_a_personal_memory(self):
        draft = '我叫小星。我记得你喜欢蓝色。'
        self.assertEqual(render('你是谁？', draft, history=['颜色呢？', '我猜你喜欢蓝色。']), '我叫小星。')
        self.assertEqual(render('你是谁？', draft, history=['我喜欢蓝色。', '好呀。']), draft)
        self.assertEqual(render('你是谁？', '我是小星，刚刚看过你的通讯录，里面有三个人。'), '我是小星。')
        quoted = '我叫小星，你说：“我记得你喜欢蓝色。”'
        self.assertEqual(render('你是谁？', quoted), quoted)

    def test_retraction_does_not_replace_a_requested_repeat_or_next_step(self):
        draft = '请原谅我之前误导了你。我收回之前说的一切。先前的建议都是错误的。'
        history = ['照片要怎么展示？', '先把合影摆在正中央。']
        self.assertEqual(render('请再念一遍。', draft, history=history), history[-1])
        tail = '抱歉，我之前全错了。之前的话你一句都别信。我也不知道自己怎么回事。'
        more = render('继续讲吧。', tail, history=history)
        self.assertIn('合影', more)
        self.assertNotRegex(more, '别信|全错|怎么回事|核对')
        corrected = '请原谅我误导了你。入口在东边，出口在西边。'
        self.assertEqual(render('你把进出口说反了。', corrected), corrected)
        self.assertEqual(render('请引用这句台词。', draft), draft)

    def test_service_language_and_substantive_answers(self):
        empty = '作为AI助手，我可以提供聊天服务。'
        self.assertIn('陪你等', render('能陪我等通知吗？', empty))
        physical = '我没法到现场替你排队，不过可以在这里陪你聊。'
        self.assertEqual(render('你能来现场陪我等吗？', physical), physical)
        stock = '感谢您对服务的支持。如有其他需求，请随时咨询。'
        useful = '下班后我陪你聊。'
        self.assertEqual(render('能陪我聊聊吗？', '感谢您的分享。' + useful), useful)

    def test_exclamation_is_not_always_good_news_and_bedtime_can_be_negated(self):
        draft = '我非常理解你的感受。'
        for item in ('第一封拒信', '第一张罚单', '第一笔罚金'):
            answer = render(f'我拿到了{item}！', draft)
            self.assertIn(item, answer)
            self.assertNotIn('恭喜', answer)
        self.assertIn('第一份工资啊，恭喜你', render('我终于拿到第一份工资了！', draft))
        self.assertEqual(render('别跟我说晚安，我只想说说。', draft), '嗯，我在听。')
        self.assertNotIn('晚安', render('最近怎么才能早点休息？', draft))
        self.assertIn('晚安', render('早点休息吧。', draft))

    def test_repeated_notice_and_requested_wording(self):
        notice = '上述建议不作为判断依据，请您自行决定。'
        answer = '可以先做一小份。能不能加量要看订单。'
        draft = notice + answer + notice
        self.assertEqual(render('能不能试做一次？', draft), answer)
        self.assertEqual(render('请保留两处免责声明。', draft), draft)
        self.assertEqual(render('能不能试做一次？', notice + answer), notice + answer)


if __name__ == '__main__':
    unittest.main()
