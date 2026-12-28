import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import reading_context
from chart_questions import (annual_group_answer, current_month_answer, direct_answer,
                             is_derived, personal_claim, relative_day_answer)


class ChartQuestionTests(unittest.TestCase):
    def setUp(self):
        self.profile = dict(hour_known=True, pillars=dict(year='己卯', month='丙子', day='戊午', hour='壬子'))

    def test_same_branch_uses_each_known_position(self):
        profile = dict(hour_known=False, pillars=dict(year='甲戌', month='乙亥', day='丁亥', hour='辛亥'))
        q = '我命里那两个亥里面都藏着什么？对我来说算什么十神？'
        answer = direct_answer(q, profile)
        for phrase in ('月支亥、日支亥', '壬为正官', '甲为正印'):
            self.assertIn(phrase, answer)
        self.assertNotIn('时支', answer)
        self.assertIn('月支子、时支子', direct_answer('我的八字里两个子藏干有哪些？', self.profile))
        three = q.replace('两', '三')
        self.assertIn('月支亥、日支亥、时支亥', direct_answer(three, dict(profile, hour_known=True)))
        for other in (three, q.replace('亥', '戌'), q.replace('我命', '他命'), q + '哪个更旺？'):
            self.assertIsNone(direct_answer(other, profile))

    def test_year_branch_vs_day_stem_and_example(self):
        profile = dict(pillars=dict(year='甲戌', day='丙辰'))
        q = '我明明属狗，怎么又说我是丙火？这俩看的是同一个字吗？'
        answer = direct_answer(q, profile)
        for phrase in ('年支戌对应狗', '日干丙属火', '丙火', '立春', '春节', '两者之间'):
            self.assertIn(phrase, answer)
        corrected = direct_answer('我属蛇为什么说我是辛金', self.profile)
        self.assertIn('属兔', corrected)
        self.assertIn('日干戊属土', corrected)
        example = '大家说的生肖是看出生那年还是那天？拿我举个例子吧。'
        self.assertIn('日支辰对应龙', direct_answer(example, profile))
        self.assertIn('年支卯对应兔', direct_answer('属相看年支还是日支，以我为例', self.profile))
        for other in (q.replace('我明明', '我爸明明'), q + '我适合什么职业？',
                      example.split('？')[0], example.replace('拿我', '拿朋友')):
            self.assertIsNone(direct_answer(other, profile))
        self.assertIsNone(direct_answer(q, dict(pillars=dict(year='甲戌'))))

    def test_current_month_changes_at_exact_jie(self):
        clock = datetime(2026, 12, 16, tzinfo=timezone.utc)
        _, start, _ = reading_context.calendar_periods(clock)['month']
        at = reading_context.TERM_TIMES[start]
        q = '我现在这个月按节气算是什么月？月干对我来说叫什么？'
        before = current_month_answer(q, self.profile, datetime.fromtimestamp(at - 1, timezone.utc))
        after = current_month_answer(q, self.profile, datetime.fromtimestamp(at, timezone.utc))
        self.assertIn('己亥月', before)
        self.assertIn('月干己为劫财', before)
        for phrase in ('庚子月', '大雪', '小寒', '月干庚为食神'):
            self.assertIn(phrase, after)
        other = '本月是什么干支？月干对应什么十神？'
        self.assertEqual(after, current_month_answer(other, self.profile, clock))
        for question in (q + '工作有变化吗？', '我出生月是什么月？月干叫什么？',
                         '下个月是什么月？月干是什么十神？', q.replace('对我', '对他')):
            self.assertIsNone(current_month_answer(question, self.profile, clock))
        self.assertIsNone(current_month_answer(q, None, clock))
        self.assertIsNone(current_month_answer(q, self.profile, clock.replace(tzinfo=None)))
        self.assertIsNone(current_month_answer(q, self.profile, clock.replace(year=1000)))

    def test_unknown_birth_hour_retains_natal_day_and_month(self):
        profile = dict(self.profile, hour_known=False)
        q = '我家里人都记不清我几点出生了，还能看出我的日主和月令吗？'
        answer = direct_answer(q, profile)
        for phrase in ('日干戊', '月支子', '时柱先留空', '23点', '只有立春交节时才同时换年'):
            self.assertIn(phrase, answer)
        self.assertIn('丙子', direct_answer('我不知道出生时辰，能确定月令和日元吗？', profile))
        self.assertIsNone(direct_answer(q, self.profile))
        for other in (q.replace('我几点', '弟弟几点'), q + '还可以算起运吗？'):
            self.assertIsNone(direct_answer(other, profile))

    def test_relative_days_use_observation_zone_unless_beijing_requested(self):
        clock = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
        profile = dict(hour_known=False, pillars=dict(year='庚午'))
        q = '今天和明天分别是什么干支日？哪天跟我年支相冲？'
        local = relative_day_answer(q, profile, clock)
        self.assertIn('今天（2026-12-15）是癸亥日', local)
        answer = relative_day_answer('按北京时间，' + q, profile, clock)
        self.assertEqual(answer, relative_day_answer(q, profile, clock.astimezone(ZoneInfo('Asia/Shanghai'))))
        for phrase in ('年柱是庚午', '今天（2026-12-16）是甲子日，子与年支午相冲',
                       '明天（2026-12-17）是乙丑日，丑与年支午不相冲', '北京时间', '23点'):
            self.assertIn(phrase, answer)

    def test_relative_day_individual_branches_and_late_hour(self):
        clock = datetime(2026, 12, 16, 23, 10, tzinfo=timezone.utc)
        answer = relative_day_answer('今天冲不冲我的日支？', self.profile, clock)
        self.assertIn('子与日支午相冲', answer)
        self.assertIn('已进入乙丑日，丑与日支午不相冲', answer)
        for q, expected in [('昨天和我的月支相冲吗', '亥与月支子不相冲'),
                            ('后天会不会冲我的时支', '寅与时支子不相冲')]:
            self.assertIn(expected, relative_day_answer(q, self.profile, clock))
        q = '明天的日柱是什么？'
        self.assertIn('乙丑日', relative_day_answer(q, dict(self.profile, hour_known=False), clock))
        self.assertIsNone(relative_day_answer(q, self.profile, clock))
        self.assertIsNone(relative_day_answer(q, None, clock))

    def test_relative_day_does_not_guess_or_drop_extra_requests(self):
        clock = datetime(2026, 12, 16, tzinfo=timezone.utc)
        profile = dict(self.profile, hour_known=False)
        for q in ('今天冲我的时支吗', '明天跟他的年支相冲吗', '翻译今天是什么干支日',
                  '今天是什么干支日？适合出门吗', '今天和明天哪天好', '今天是什么日子',
                  '今天晚上十一点冲我年支吗', '今天冲我的年支还是月支', '今天的运势怎么样'):
            self.assertIsNone(relative_day_answer(q, profile, clock), q)
        self.assertIsNone(relative_day_answer('今天冲我年支吗', None, clock))

    def test_year_pair_adds_only_the_missing_branch(self):
        clock = datetime(2026, 12, 16, tzinfo=timezone.utc)
        profile = dict(hour_known=False, pillars=dict(year='辛未', month='癸巳', day='辛酉', hour='己丑'))
        q = '今年和明年哪年跟我原来的三个地支更容易凑成一组？'
        answer = annual_group_answer(q, profile, clock)
        for phrase in ('只有2026年能补齐', '时柱未知', '未、巳、酉', '2026年丙午，午补齐巳午未三会火方',
                       '2027年丁未，未与原局同支，没有新增组合'):
            self.assertIn(phrase, answer)
        for char in '丑亥卯':
            self.assertNotIn(char, answer)
        for other in (q.replace('我', '朋友'), q + '适合结婚吗？', '如果换成甲子时，' + q,
                      q.replace('三个', '四个'), q.replace('明年', '今年'), q.replace('今年', '1000年')):
            self.assertIsNone(annual_group_answer(other, profile, clock), other)
        self.assertIsNone(annual_group_answer(q, None, clock))

    def test_year_pair_distinguishes_existing_and_new_triples(self):
        clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
        profile = dict(hour_known=True, pillars=dict(year='甲子', month='戊辰', day='壬申', hour='乙卯'))
        q = '2028年和2034年，哪一年能和我的地支凑齐三合或三会？'
        answer = annual_group_answer(q, profile, clock)
        self.assertIn('原局已齐的申子辰三合水局不计入新增', answer)
        self.assertIn('2028年戊申，申与原局同支，没有新增组合', answer)
        self.assertIn('2034年甲寅，寅补齐寅卯辰三会木方', answer)
        only = annual_group_answer(q.replace('三合或三会', '三合'), profile, clock)
        self.assertIn('两年都没有新增组合', only)
        self.assertNotIn('三会', only)

    def test_matching_columns_and_unverified_recollection(self):
        q='我看到自己的八字里有两组字一模一样，是排错了吗？'
        p=dict(hour_known=True,pillars=dict(year='乙丑',month='甲申',day='辛卯',hour='辛卯'))
        self.assertIn('日柱、时柱同为辛卯',direct_answer(q,p))
        self.assertIn('没有整柱',direct_answer(q,dict(p,hour_known=False)))
        self.assertIsNone(direct_answer(q+'还想问财运',p))
        self.assertTrue(personal_claim('我属猴，所以就是金命吗？'))
        self.assertIn('转述',direct_answer('我妈说我五行缺水，是连藏在地支里的也算过了吗？',p))

    def test_zodiac_uses_year_even_if_two_other_branches_agree(self):
        answer = direct_answer('我一直以为自己属鼠，怎么家里人说我看错了？按这个盘我到底属什么？', self.profile)
        for word in ('属兔', '年支卯', '子对应鼠', '月支、时支'):
            self.assertIn(word, answer)
        self.assertIn('属兔', direct_answer('我是不是属马？', self.profile))
        self.assertIn('属兔', direct_answer('我属什么动物呀？', self.profile))
        self.assertIn('属龙', direct_answer('请问我的生肖是什么？', dict(hour_known=False, pillars=dict(year='庚辰'))))
        self.assertIsNone(direct_answer('我属什么？', None))

    def test_zodiac_and_day_branch_use_different_positions(self):
        profile = dict(pillars=dict(year='辛未', day='丁酉'))
        answer = direct_answer('我妈说我属羊，可我看自己日柱是鸡，到底平时该报哪个？', profile)
        for phrase in ('属羊', '年支未对应羊', '日支酉对应鸡', '立春', '春节'):
            self.assertIn(phrase, answer)
        # The day animal in the question is not authoritative.
        other = direct_answer('家里说我属兔，但我的日支对应鸡，我应该报哪个属相？', self.profile)
        self.assertIn('日支午对应马', other)
        self.assertIn('属兔', other)
        self.assertIsNone(direct_answer('我妈属羊，我日支是鸡，我该报哪个？', profile))
        self.assertIsNone(direct_answer('我妈说我属羊，可我日支是鸡，我该报哪个？和谁合？', profile))

    def test_own_day_element_uses_day_stem(self):
        for question in ('人家说自己是水命火命，我要是按日主算呢？', '我的日主五行属什么？',
                         '按我的日元算，我是哪一行？', '我日干属什么？'):
            with self.subTest(question=question):
                answer = direct_answer(question, self.profile)
                self.assertIn('戊属阳土', answer)
                self.assertIn('戊午', answer)
        self.assertIn('癸属阴水', direct_answer('按日主我是什么命？', dict(pillars=dict(day='癸酉'))))
        for question in ('她的日主属什么？', '我是水命吗？', '如果日主是甲，我是哪一行？',
                         '我的日主是什么五行，喜什么？', '不看我的盘，说说日主五行是什么'):
            self.assertIsNone(direct_answer(question, self.profile))

    def test_visible_stem_claims_check_position_before_label(self):
        profile = dict(hour_known=False, pillars=dict(year='戊寅', month='癸亥', day='丙辰'))
        check = '有人把我年干的戊标成食神，月干的癸标成正官，这俩都对吗？'
        answer = direct_answer(check, profile)
        self.assertIn('年干戊为食神，标对了', answer)
        self.assertIn('月干癸为正官，标对了', answer)
        changed = direct_answer(check, self.profile)
        self.assertIn('年干应为己，对应劫财', changed)
        self.assertIn('月干应为丙，对应偏印', changed)
        answer = direct_answer('我年干是伤官、月干是正官，对吗？', profile)
        self.assertIn('年干戊为食神，标错了', answer)
        self.assertIn('月干癸为正官，标对了', answer)
        answer = direct_answer('我的年干和时干分别是什么十神？', profile)
        self.assertIn('年干戊为食神', answer)
        self.assertIn('时柱未知', answer)
        for question in ('他年干是食神吗？', '假设年干是食神，月干是正官，对吗？',
                         '年干和月干是什么十神？能说明什么？', '有人说我年干是食神，对吗？会有钱吗？'):
            self.assertIsNone(direct_answer(question, profile))

    def test_reported_stem_needs_self_reference(self):
        for q in ('别人月干是什么十神？', '有人年干是正财吗？', '别人说她月干是偏印，对吗？'):
            self.assertIsNone(direct_answer(q, self.profile), q)
        for q in ('别人说我的月干是偏印，对吗？', '有人把我月干标成偏印，对吗？'):
            self.assertIn('月干丙为偏印，标对了', direct_answer(q, self.profile), q)

    def test_inference_uses_hour_only_and_distinguishes_clock(self):
        answer = direct_answer('能从时柱倒推出具体几点几分吗？', dict(self.profile, hour=23, minute=49))
        for word in ('不能', '壬子', '23:00', '次日01:00', '若用真太阳时'):
            self.assertIn(word, answer)
        self.assertNotIn('23:49', answer)
        early = dict(hour_known=True, pillars=dict(hour='乙卯'))
        question = '我只记得天亮的时候出生，时柱能反推准确的出生时间吗？'
        self.assertIn('05:00 到 07:00 前', direct_answer(question, early))
        self.assertIn('乙卯', direct_answer('根据时柱可以倒推我出生的具体时间吗？', early))
        self.assertIsNone(direct_answer(question, dict(early, hour_known=False)))
        self.assertIsNone(direct_answer(question, dict(hour_known=True, pillars={})))

    def test_hour_range_and_vague_recollection(self):
        question = '我出生那会儿大概是几点到几点？'
        self.assertIn('23:00 到 次日01:00 前', direct_answer(question, self.profile))
        other = dict(hour_known=True, pillars=dict(hour='己未'))
        self.assertIn('13:00 到 15:00 前', direct_answer('我大约是几点到几点出生的？', other))
        unknown = dict(self.profile, hour_known=False)
        self.assertIn('时柱未知', direct_answer(question, unknown))
        vague = '家里只记得我是下午生的，能直接把时柱补上吗？'
        answer = direct_answer(vague, unknown)
        for phrase in ('不能', '留空', '核实当地钟点'):
            self.assertIn(phrase, answer)
        self.assertNotIn('壬子', answer)
        self.assertIn('已有时柱己未', direct_answer('只知道我晚上出生，能确定时柱吗？', other))

    def test_season_from_month_branch_with_term_boundaries(self):
        for month, phase, start, end in (('丙子','仲冬','大雪','小寒'), ('乙丑','季冬','小寒','立春'),
                                         ('丙寅','孟春','立春','惊蛰'), ('戊申','孟秋','立秋','白露')):
            profile = dict(hour_known=False, pillars=dict(month=month))
            answer = direct_answer('按节气看，我出生在什么季节的哪一段？', profile)
            self.assertIn(phase, answer)
            self.assertLess(answer.index(start), answer.index(end))

    def test_repeated_branch_counts_use_only_known_positions(self):
        question = '我这八字里，哪个地支出现了两回？'
        self.assertIn('子出现了2次，在月支、时支', direct_answer(question, self.profile))
        self.assertIn('没有恰好出现2次', direct_answer(question, dict(self.profile, hour_known=False)))
        two = dict(self.profile, pillars=dict(self.profile['pillars'], year='庚午'))
        answer = direct_answer('我的命盘中哪些地支重复了？', two)
        self.assertIn('年支、日支', answer)
        self.assertIn('月支、时支', answer)
        three = dict(self.profile, pillars=dict(self.profile['pillars'], year='庚子'))
        self.assertIn('没有恰好出现2次', direct_answer(question, three))
        self.assertIn('子出现了3次', direct_answer('哪个地支出现了三次？', three))

    def test_gender_question_is_general_and_covers_boundaries(self):
        for question in ('两个人同一天同一个时辰出生，一个男生一个女生，排出来的四柱会有区别吗？',
                         '性别会改变排盘吗？', '男生和女生同一天同一个时辰出生，八字一样吗？', '男女同日同时辰出生，八字一样吗？'):
            with self.subTest(question=question):
                answer = direct_answer(question, None)
                for word in ('不改变四柱', '交节', '月柱', '立春', '年柱', '起运年龄未必不同'):
                    self.assertIn(word, answer)

    def test_leave_mixed_requests_to_composer(self):
        for question in ('按这个盘我属什么？我适合换工作吗？', '我的生肖是什么，生日呢？',
                         '我属啥动物，跟谁合？', '我出生在哪个季节，喜用是什么？',
                         '我出生是几点到几点？还能看出什么？', '哪些地支重复了，说明什么？',
                         '只知道我早上出生，能补齐时柱吗？会影响大运吗？',
                         '时柱能反推出分钟吗？还能看出什么？', '性别会改变四柱吗？顺便算算我的大运'):
            with self.subTest(question=question):
                self.assertIsNone(direct_answer(question, self.profile))
                self.assertTrue(is_derived(question))

    def test_profile_and_unrelated_questions(self):
        for question in ('我的四柱是什么？', '我的出生时间是几点几分？', '我填的性别和四柱是什么？',
                         '性别、四柱', '我的时柱是什么？', '几点做饭？', '我属什么星座？', '我属龙。'):
            with self.subTest(question=question):
                self.assertIsNone(direct_answer(question, self.profile))
                self.assertFalse(is_derived(question))

    def test_other_charts_and_text_tasks(self):
        for question in ('我妈属什么？', '朋友的生肖是什么？', '他时柱能反推到几点吗？',
                         '她出生在什么季节？', '我弟出生时是几点到几点？', '他的八字里哪个地支重复了？',
                         '家里只记得她是下午生的，能补上时柱吗？',
                         '如果是乙酉年出生，按这个盘我属什么？', '翻译“我的生肖是什么”', '按春节我属什么？'):
            with self.subTest(question=question):
                self.assertIsNone(direct_answer(question, self.profile))

    def test_lookup_not_inference_and_explicit_branch(self):
        self.assertFalse(is_derived('出生时辰是几点？'))
        self.assertIn('本气是乙',direct_answer('我的年支藏干是什么？',self.profile))
        self.assertIsNone(direct_answer('我的年支未里藏什么？',self.profile))
        self.assertIsNone(direct_answer('我的年支藏干是什么？跟日支的关系如何？',self.profile))
        self.assertIsNone(direct_answer('时柱藏干是什么？',dict(self.profile,hour_known=False)))
        self.assertIn('癸为正财',direct_answer('我月柱底下那个子里都藏了什么？放在我的盘里分别叫什么十神？', self.profile))

    def test_elements_distinguish_branch_and_hidden_stems(self):
        profile = dict(hour_known=False, pillars=dict(year='丙戌', month='丙申', day='甲寅', hour='壬子'))
        for question in ('我把填进去的六个字挨个数了一遍，没瞧见水，这就算五行缺水吗？',
                         '藏干里有没有水？', '缺水吗？', '我八字里藏着水吗？'):
            with self.subTest(question=question):
                answer = direct_answer(question, profile)
                self.assertEqual(answer, '有水，月支申藏壬水（偏印）。时柱未知，已知三柱的天干和地支本属都未见水。')
                self.assertNotIn('时干壬', answer)
                self.assertNotIn('时支子', answer)
        full = dict(profile, hour_known=True)
        for question in ('我数了半天，八个字里没看见土，算完全缺土吗？金呢？',
                         '我五行缺不缺金和土？', '盘里有藏土吗？还有金呢？'):
            with self.subTest(question=question):
                answer = direct_answer(question, full)
                for phrase in ('年支戌属土', '月支申属金', '年支戌藏辛金（正官）', '月支申藏戊土（偏财）'):
                    self.assertIn(phrase, answer)
                self.assertNotIn('申属土', answer)
                self.assertNotIn('戌属金', answer)
        self.assertIn('时干壬属水，时支子属水', direct_answer('我八字有水吗？', full))
        self.assertIn('五行都有', direct_answer('我的五行缺哪一行？', full))

    def test_multiple_hidden_elements_share_one_scope(self):
        pillars = dict(year='己丑', month='戊辰', day='戊戌', hour='己未')
        for known in (False, True):
            answer = direct_answer('我五行缺不缺金和水？', dict(hour_known=known, pillars=pillars))
            self.assertEqual(answer.count('时柱未知'), 0 if known else 1)
            self.assertIn('有金，年支丑藏辛金（伤官）、日支戌藏辛金（伤官）', answer)
            self.assertIn('有水，年支丑藏癸水（正财）、月支辰藏癸水（正财）', answer)

    def test_visible_and_hidden_element_comparison(self):
        profile = dict(hour_known=True, pillars=dict(year='甲戌', month='丁卯', day='壬子', hour='癸卯'))
        question = '看我这八个字，光看明面上和把地支里藏的也算进去，缺的五行有区别吗？'
        for q in (question, '我五行有没有缺？', '我的八字五行齐不齐？', '我五行缺什么？'):
            answer = direct_answer(q, profile)
            for phrase in ('结果不同', '地支本属，未见金', '算入藏干，五行都有', '金只见于藏干，年支戌藏辛金',
                           '年柱甲戌，甲属木', '年支戌藏戊土', '月柱丁卯', '日柱壬子', '时柱癸卯'):
                self.assertIn(phrase, answer, q)
            self.assertNotIn('戊戌', answer)
        for q in ('她的八字五行有缺吗？', '换成甲子时，我五行有缺吗？', question + '我身弱吗？',
                  '我的五行齐不齐，喜忌是什么？', '我五行有缺吗，怎么补？'):
            self.assertIsNone(direct_answer(q, profile), q)
        self.assertIsNone(direct_answer(question, None))

    def test_element_overview_ignores_unverified_hour(self):
        profile = dict(hour_known=False, pillars=dict(year='己卯', month='丙子', day='戊午', hour='庚申'))
        answer = direct_answer('我的五行是否有缺？', profile)
        for phrase in ('时柱未知', '结果相同', '算入藏干，仍未见金'):
            self.assertIn(phrase, answer)
        self.assertNotIn('庚', answer)
        self.assertNotIn('申', answer)
        answer = direct_answer('缺金吗？', profile)
        for phrase in ('时柱未知', '年、月、日三柱', '补齐时柱', '金在天干、地支本属和藏干中都没见到'):
            self.assertIn(phrase, answer)
        self.assertIn('时干庚属金', direct_answer('缺金吗？', dict(profile, hour_known=True)))

    def test_absent_element_and_out_of_scope(self):
        answer = direct_answer('我八字五行缺什么？', self.profile)
        self.assertIn('算入藏干，仍未见金', answer)
        self.assertIn('金在天干、地支本属和藏干中都没见到', answer)
        self.assertIn('日支午藏丁火（正印）', answer)
        for question in ('我的五行缺什么，该补水吗？', '我缺土吗，金是不是喜神？',
                         '她的八字缺水吗？', '我八字有什么？', '翻译“我缺金吗”',
                         '如果我时柱是甲子，算缺水吗？', '今天有没有水？', '我还缺什么？'):
            with self.subTest(question=question):
                self.assertIsNone(direct_answer(question, self.profile))
        self.assertIsNone(direct_answer('五行缺啥？', None))

    def test_first_luck_requires_an_actual_date(self):
        ask='我几岁几个月开始走第一步大运？'
        for q in ('你还记得我在哪出生？我几岁起运？', '我记得女儿晚上出生的，几岁起运？',
                  '我记得自己是晚上出生的？我几岁起运？'):
            self.assertIsNone(direct_answer(q, self.profile), q)
        self.assertIn('出生日期', direct_answer('我只记得自己是晚上出生的，我几岁起运？', self.profile))
        for gender, direction in [('male','逆行'),('female','顺行')]:
            prof=dict(self.profile,gender=gender)
            answer=direct_answer(ask, prof)
            self.assertIn(direction,answer)
            self.assertIn('出生日期',answer)
            self.assertIsNone(direct_answer(ask+'还想看桃花。',prof))
            self.assertIsNone(direct_answer(ask,dict(prof,year=1999,month=4,day=1)))
