"""Verify the delivered text as well as the action on synthetic inputs."""
import json
import unittest

from learning_consistency import CASES, run


def replay(question, prior, draft, facts, version=1):
    return run(dict(question=question, history=['上一轮问题', prior] if prior else [],
                    context=dict(draft=draft, facts=facts)), version)


class ConsistencyTests(unittest.TestCase):
    def test_public_cases_are_repeatable_without_labels(self):
        for row in CASES:
            case = {k: row[k] for k in ('question', 'history', 'context')}
            original = json.dumps(case)
            with self.subTest(row=row['id']):
                before = run(case, 0)
                after = run(case, 1)
                self.assertEqual(after['actual'], row['expect'])
                for version, result in enumerate([before, after]):
                    self.assertEqual(run(case, version), result)
                    self.assertEqual(json.loads(json.dumps(result)), result)
                    self.assertGreaterEqual(len(result['trace']), 2)
                    self.assertTrue(result['output'])
                self.assertEqual(json.dumps(case), original)

    def test_baseline_uses_old_flow_correction_and_claim_review(self):
        flow = replay('今年的流年呢？', '', '今年流年为甲辰。', {'流年': '丙午'}, 0)
        self.assertEqual(flow['output'], '本次所查流年为丙午。')
        report = replay('刚才的流日核对了吗？', '今天是辛亥日。',
                        '前面我把流日报成庚戌了，算错了。', {'流日': '辛亥'}, 0)
        self.assertEqual(report['output'], '核对过了，流日是辛亥，和上一答一致。')

    def test_change_only_the_checked_fact(self):
        args = ('再核对一下。', '日主为乙木。', '你说得对，我之前算错了。日主是甲木。')
        same = replay(*args, {'日干': '乙'})
        self.assertEqual(same['actual']['decision'], 'verify')
        self.assertIn('乙木', same['output'])
        self.assertNotRegex(same['output'], '甲木|错了|撤回')
        corrected = replay(*args, {'日柱': '甲申'})
        self.assertEqual(corrected['actual']['decision'], 'correct')
        self.assertRegex(corrected['output'], '乙木.*甲木')
        disputed = replay(*args, {'日干': '乙', '日柱': '甲申'})
        self.assertEqual(disputed['actual']['decision'], 'clarify')
        self.assertIn('？', disputed['output'])

    def test_do_not_claim_a_check_without_evidence(self):
        for draft in ('已经核对过，日柱为乙未。', '我之前的判断全错了。'):
            result = replay('确定吗？', '日柱为乙未。', draft, {'出生地': '广州'})
            self.assertEqual(result['actual']['decision'], 'verify')
            self.assertNotRegex(result['output'], '核对过|错了|广州')
        unknown = replay('接着讲。', '', '你的时柱是戊午。', {'时柱': '未知'})
        self.assertNotIn('戊午', unknown['output'])

    def test_non_assertions_and_equivalent_forms(self):
        for draft in ('我如果说错了，欢迎指出。', '我没说错。', '日主是戊土？', '日主不是戊土。', '你的生日是5月2号。'):
            result = replay('接着说。', '日主是庚金。', draft, {'日主': '庚', '生日': '5月2日'})
            self.assertEqual(result['actual']['decision'], 'keep', draft)
            self.assertEqual(result['output'], draft)

    def test_ordinary_field_can_be_checked_without_chart(self):
        result = replay('原来的地点对吗？', '面试地点是西楼。', '面试地点是西楼。', {'面试地点': '东楼'})
        self.assertEqual(result['actual']['decision'], 'correct')
        self.assertRegex(result['output'], '西楼.*东楼')

    def test_missing_context_has_no_made_up_answer(self):
        for version in (0, 1):
            self.assertIn('缺少', run({'question': '再看一下。'}, version)['output'])

    def test_verifying_another_person_does_not_publish_or_cite_account_data(self):
        own = ['我的日主呢？', '你的日主是癸水。']
        sibling = own + ['现在只看我妹妹。', '你妹妹的日主是辛金。']
        for history, question, draft in (
                (sibling, '你确定吗？', '日主是辛金。'),
                (sibling, '你确定吗？', '你妹妹的日主是辛金。'),
                (sibling, '核实一下。', '日主是辛金。'),
                (own, '你确定吗？', '她的日主是辛金。'),
                (own, '你确定吗？', '你妹妹是辛金。'),
                (own + ['我替张三问财运。', '日主为辛金。'], '再核对一下。', '日主是辛金。'),
                (own + ['帮我和朋友合盘。', '先看两人。'], '你确定吗？', '流年为乙巳。')):
            with self.subTest(question=question, draft=draft, history=history):
                result = run(dict(question=question, history=history,
                                  context=dict(draft=draft, facts={'日主': '癸水', '流年': '丙午'})), 1)
                self.assertEqual(result['actual']['decision'], 'verify')
                self.assertRegex(result['output'], '缺|无法确认|没法确认')
                self.assertNotRegex(result['output'], '核对过|和前面说的一致|说错了')
                self.assertNotRegex(json.dumps(result, ensure_ascii=False), '癸水|丙午')
                self.assertTrue(result['evidence']['non_owner'])
                if history == own:
                    self.assertTrue(result['evidence']['draft_non_owner'])
                self.assertEqual(result['evidence']['facts'], {})
                self.assertEqual(result['evidence']['prior'], {})

    def test_switch_back_to_account_excludes_elliptical_third_party_claims(self):
        history = ['我的日主呢？', '你的日主是癸水。', '现在只看我妹妹。', '日主是辛金。',
                   '再说一遍。', '日主是辛金。']
        result = run(dict(question='现在只看我，核实一下。', history=history,
                          context=dict(draft='日主是癸水。', facts={'日柱': '癸未'})), 1)
        self.assertEqual(result['actual']['decision'], 'verify')
        self.assertIn('癸水', result['output'])
        self.assertNotIn('辛金', json.dumps(result, ensure_ascii=False))
        self.assertFalse(result['evidence']['non_owner'])
        self.assertEqual(result['evidence']['facts']['日柱'], ['癸未'])
        self.assertEqual(result['evidence']['prior'], {'日主': ['癸水']})

    def test_do_not_resolve_pronoun_by_the_date_the_draft_picked(self):
        facts = {'堂姐出生日期': '正月初一', '表姐生日': '八月初七'}
        history = ['说说堂姐和表姐的生日。', '她们不是同一天出生的。']
        for date in facts.values():
            result = run(dict(question='她是哪天出生的？', history=history,
                              context=dict(draft=f'她出生在{date}。', facts=facts)), 1)
            self.assertEqual(result['actual']['decision'], 'clarify')
            self.assertIn('堂姐', result['output'])
            self.assertIn('表姐', result['output'])
            self.assertNotIn(date, result['output'])
            self.assertEqual(result['evidence']['ambiguity']['field'], '生日')
        chosen = run(dict(question='只说表姐的生日。', history=history,
                          context=dict(draft='她是八月初七出生的。', facts=facts)), 1)
        self.assertEqual(chosen['actual']['decision'], 'keep')
        self.assertIn('八月初七', chosen['output'])

    def test_conflicting_records_are_not_resolved_by_dictionary_order(self):
        entries = [('出生证出生地点', '西安'), ('户口本出生地', '咸阳')]
        for order in (entries, entries[::-1]):
            result = replay('出生地应该按哪份？', '', '出生地按西安。', dict(order))
            self.assertEqual(result['actual']['decision'], 'clarify')
            self.assertRegex(result['output'], '出生证[^，。]*西安')
            self.assertRegex(result['output'], '户口本[^，。]*咸阳')
            self.assertEqual(result['evidence']['ambiguity']['sources'], {'出生证': ['西安'], '户口本': ['咸阳']})
        equal = replay('按哪个时辰看？', '', '按子时。', {'记录一时辰': '子', '记录二出生时辰': '子时'})
        self.assertEqual(equal['actual']['decision'], 'keep')

    def test_birth_date_hour_and_location_are_distinct(self):
        for value, field in [('未时', '时辰'), ('凌晨三点', '出生时间'), ('六月九日', '生日'), ('日照', '出生地')]:
            result = replay('再核实一下。', f'你出生在{value}。', f'你在{value}出生。', {field: value})
            self.assertEqual(result['actual']['decision'], 'verify')
            self.assertEqual(result['evidence']['prior'], {field: [value]})
            self.assertIn(field, result['output'])
        result = replay('先查证一下。', '记的是早上八点。', '我说错了，你出生在晚上九点。', {})
        self.assertEqual(result['actual']['decision'], 'verify')
        self.assertIn('出生时间', result['output'])
        self.assertNotIn('出生地', json.dumps(result, ensure_ascii=False))
        self.assertNotIn('晚上九点', result['output'])

    def test_spoken_time_is_compared_by_hour_and_minute(self):
        case = dict(question='请再核实我的出生时间。', history=['几点出生？', '下午两点半。'])
        for recorded, action in [('14:30', 'verify'), ('02:30', 'correct')]:
            answer = run(dict(case, context=dict(draft='你是下午两点三十分出生的。', facts={'出生时间': recorded})), 1)
            self.assertEqual(answer['actual']['decision'], action)
            self.assertIn(recorded, answer['output'])
            self.assertNotIn('缺少', answer['output'])
        year = replay('我的出生年份呢？', '', '你出生于二〇〇五年。', {'出生年份': 2008})
        self.assertEqual(year['actual']['decision'], 'correct')
        self.assertIn('2008年', year['output'])

    def test_reporter_and_owner_are_independent(self):
        facts = {'本人日主': '己土', '妹妹日主': '壬水'}
        mine = replay('我妹妹觉得你看错了，请核对我的日主。', '日主是己土。', '日主是己土。', facts)
        other = replay('核实一下我妹妹的日主。', '日主是己土。', '你妹妹的日主是甲木。', facts)
        for result, expected, value in [(mine, 'verify', '己土'), (other, 'correct', '壬水')]:
            self.assertEqual(result['actual']['decision'], expected)
            self.assertIn(value, result['output'])
            self.assertEqual(result['evidence']['facts'], {'日主': [value]})

    def test_background_does_not_choose_the_owner_of_a_later_check(self):
        for key in ('出生地', '本人出生地'):
            facts = {key: '衡阳', '姐姐的出生地': '泉州'}
            for question in ('我的生日是爸爸告诉我的，我想核对姐姐的出生地。',
                             '我姐姐出生地在哪？', '姐姐的时辰不用重复，出生地是哪里？'):
                result = replay(question, '', '出生地是西安。', facts)
                self.assertEqual(result['actual']['decision'], 'correct')
                self.assertIn('泉州', result['output'])
                self.assertEqual(result['evidence']['subject'], '姐姐')
                self.assertNotIn('衡阳', str(result))
            mine = replay('姐姐的生日是爸爸告诉我的，核对我的出生地。', '', '出生地是西安。', facts)
            self.assertIn('衡阳', mine['output'])
            self.assertNotIn('泉州', str(mine))

    def test_multiple_fields_belong_to_one_relative(self):
        facts = {'年柱': '己未', '月柱': '壬申', '时柱': '甲子',
                 '弟弟年柱': '乙卯', '弟弟月柱': '己巳', '弟弟时柱': '壬寅'}
        result = replay('我的生辰是爸爸告诉我的，核对弟弟的年柱、月柱和时柱。', '',
                        '年柱是丁卯，月柱是壬午，时柱是甲申。', facts)
        self.assertRegex(result['output'], '乙卯.*己巳.*壬寅')
        self.assertNotRegex(str(result), '己未|壬申|甲子')

    def test_skipping_an_attribute_preserves_the_person_until_an_explicit_switch(self):
        facts = {'出生时间': '上午十点', '哥哥出生时间': '下午四点', '哥哥出生地': '南平'}
        for end, person, value in [('只核实出生时间。', '哥哥', '下午四点'),
                                   ('核实我自己的出生时间。', '', '上午十点'),
                                   ('换成我，只核实出生时间。', '', '上午十点')]:
            answer = replay('哥哥的出生地不用重复了，' + end, '', '出生时间是上午九点。', facts)
            self.assertEqual(answer['evidence'].get('subject', ''), person)
            self.assertEqual(answer['evidence']['facts']['出生时间'], [value])
            self.assertIn(value, answer['output'])
            self.assertNotIn('南平', answer['output'])

    def test_non_chart_field_and_implied_followup(self):
        case = dict(question='再核对一下，集合点是哪儿？', history=['集合点定好了吗？', '东站。'])
        answer = run(dict(case, context=dict(draft='是东站。', facts={'集合点': '西站'})), 1)
        self.assertEqual(answer['actual']['decision'], 'correct')
        self.assertIn('西站', answer['output'])
        conflict = run(dict(case, context=dict(draft='还是按东站吧。', facts={'集合点': ['东站', '西站']})), 1)
        self.assertEqual(conflict['actual']['decision'], 'clarify')
        self.assertRegex(conflict['output'], '东站.*西站.*？')

    def test_both_swapped_fields_are_answered(self):
        result = replay('请核实我的现住地和出生地。', '你在长沙出生，目前住重庆。',
                        '你出生在长沙，现在住在重庆。', {'出生地': '重庆', '现居地': '长沙'})
        self.assertEqual(result['actual']['decision'], 'correct')
        self.assertIn('出生地是重庆', result['output'])
        self.assertIn('现居地是长沙', result['output'])

    def test_source_and_aliases_still_supply_one_value(self):
        record = replay('昨天说的生日能核实一下吗？', '你的生日是2001-01-09。',
                        '你是二〇〇一年一月九日出生的。', {'出生证生日': '2001-01-10'})
        self.assertEqual(record['actual']['decision'], 'correct')
        self.assertRegex(record['output'], '2001-01-09.*2001-01-10')
        alias = replay('核实一下我妹妹的日主。', '', '你妹妹的日主是甲木。',
                       {'妹妹日主': '癸水', '妹妹日元': '癸'})
        self.assertEqual(alias['actual']['decision'], 'correct')
        self.assertEqual(alias['evidence']['facts'], {'日主': ['癸水']})
        unrelated = replay('请核实我妹妹的出生地。', '', '你妹妹出生在遵义。',
                           {'户口本出生地': '安顺', '出生证出生地': '长治'})
        self.assertEqual(unrelated['actual']['decision'], 'verify')
        self.assertNotRegex(json.dumps(unrelated, ensure_ascii=False), '安顺|长治')

    def test_last_answer_cannot_erase_a_conflict_without_a_record(self):
        result = run(dict(question='部门到底是哪个？', history=['部门是什么？', '部门是销售。', '再确认一下。', '部门是财务。'],
                          context=dict(draft='部门是财务。', facts={})), 1)
        self.assertEqual(result['actual']['decision'], 'clarify')
        self.assertRegex(result['output'], '销售.*财务')

    def test_ordered_fields_retain_correct_answers_and_pending_values(self):
        facts = {'年柱': '己巳', '月柱': '丙寅', '日柱': '甲申'}
        draft = '日柱是甲子，年柱是己巳，月柱是丙寅。'
        answer = replay('顺次核实月柱、日柱和年柱。', '', draft, facts)
        self.assertEqual(answer['actual']['decision'], 'correct')
        self.assertRegex(answer['output'], '月柱是丙寅.*日柱是甲申.*年柱是己巳')
        self.assertNotIn('甲子', answer['output'])
        for value, action in [(['甲申', '甲子'], 'clarify'), ('未知', 'verify')]:
            pending = replay('核实年柱和日柱。', '', draft, dict(facts, 日柱=value))
            self.assertEqual(pending['actual']['decision'], action)
            self.assertRegex(pending['output'], '年柱是己巳.*日柱')
            self.assertNotIn('日柱是甲子', pending['output'])
        missing = replay('核对年柱和时柱。', '', '年柱是己巳，时柱是己卯。', facts)
        self.assertRegex(missing['output'], '年柱是己巳.*时柱还没有核实')
        self.assertNotIn('己卯', missing['output'])

    def test_location_order_and_exclusion_are_independent(self):
        draft = '宜宾是你目前居住的城市，海口是你的出生地。'
        facts = {'出生地': '宜宾', '现居地': '海口'}
        both = replay('我想核对一下出生地和现居地。', '', draft, facts)
        self.assertEqual(both['actual']['decision'], 'correct')
        self.assertRegex(both['output'], '出生地是宜宾.*现居地是海口')
        one = replay('只问现居地，不必再说出生地。', '', draft, facts)
        self.assertFalse(one['evidence']['non_owner'])
        self.assertIn('现居地是海口', one['output'])
        self.assertNotRegex(one['output'], '出生地|宜宾')
        off_topic = replay('我出生地填哪儿？', '', '你现在住在海口。', facts)
        self.assertIn('出生地是宜宾', off_topic['output'])
        self.assertNotIn('海口', off_topic['output'])

    def test_place_without_a_copula_is_checked_in_both_directions(self):
        for field in ('出生地', '现居地'):
            for proposed, actual in [('南昌', '福州'), ('福州', '南昌')]:
                question = f'我的{field}在哪儿？'
                draft = f'{field}{proposed}。'
                wrong = replay(question, '', draft, {field: actual})
                self.assertEqual(wrong['actual']['decision'], 'correct')
                self.assertIn(actual, wrong['output'])
                self.assertNotIn(proposed, wrong['output'])
                self.assertIn(f'草稿{field}为{proposed}', str(wrong['trace']))
                right = replay(question, '', draft, {field: proposed})
                self.assertEqual(right['actual']['decision'], 'keep')
                self.assertEqual(right['output'], draft)
        for draft in ('出生地福州？', '出生地尚未确认。', '出生地和现居地要分开写。'):
            answer = replay('继续。', '', draft, {'出生地': '南昌'})
            self.assertEqual(answer['output'], draft)

    def test_mentioning_a_record_is_not_selecting_it(self):
        facts = {'户口本出生地': '南平', '出生证出生地': '龙岩'}
        for question in ('记不清出生证放哪了，这两个出生地到底按哪个？', '出生地按出生证还是户口本？'):
            answer = replay(question, '', '出生地填南平。', facts)
            self.assertEqual(answer['actual']['decision'], 'clarify')
            self.assertIn('南平', answer['output'])
            self.assertIn('龙岩', answer['output'])
            self.assertIn('？', answer['output'])
        chosen = replay('只看出生证，请核实出生地。', '', '出生地填南平。', facts)
        self.assertEqual(chosen['actual']['decision'], 'correct')
        self.assertIn('龙岩', chosen['output'])

    def test_calendar_is_distinct_from_a_date_within_that_calendar(self):
        calendar = replay('核实一下我选择的历法。', '用的是阳历。', '档案里是公历。', {'历法': '公历'})
        self.assertEqual(calendar['actual']['decision'], 'verify')
        self.assertIn('公历', calendar['output'])
        self.assertEqual(calendar['evidence']['prior'], {'历法': ['阳历']})
        dates = {'阳历生日': ['八月七日', '七月八日'], '农历生日': '六月二日'}
        unsure = replay('阳历是哪一天？', '', '生日是八月七日。', dates)
        self.assertEqual(unsure['actual']['decision'], 'clarify')
        self.assertRegex(unsure['output'], '公历.*八月七日.*七月八日.*？')
        self.assertNotIn('六月二日', unsure['output'])
        known = replay('请核对我的农历生日。', '', '生日是六月三日。', dates)
        self.assertEqual(known['actual']['decision'], 'correct')
        self.assertIn('六月二日', known['output'])

    def test_reported_alternatives_and_multiple_owners(self):
        records = {'出生时间': ['08:00', '10:00']}
        other = replay('我母亲和我父亲的出生时间不同，按谁的排？', '', '就用八点。', records)
        self.assertEqual(other['actual']['decision'], 'clarify')
        self.assertNotRegex(json.dumps(other, ensure_ascii=False), '08:00|10:00')
        own = replay('我妈和我姐记的出生时间不同，哪一个能用？', '', '用八点。', records)
        self.assertEqual(own['actual']['decision'], 'clarify')
        self.assertRegex(own['output'], '08:00.*10:00.*？')

    def test_retraction_does_not_discard_practical_advice(self):
        answer = replay('还能从哪一步开始做？', '可以先试问一个人。',
                        '你说得对，我刚才说错了。先列出三项需求。', {})
        self.assertEqual(answer['actual']['decision'], 'keep')
        self.assertEqual(answer['output'], '先列出三项需求。')
