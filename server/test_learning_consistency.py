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

    def test_selected_person_overrides_draft_and_pair_history(self):
        case = dict(history=['我和小陈的盘有什么不同？', '两人都是丙火。'],
                    question='换成我，核对我的日主和月柱。')
        facts = {'小陈日主': '丙火', '日主': '甲木', '月柱': '庚午'}
        for draft in ('小陈的日主是丙火。', '你本人的日主为丙火，和小陈一样。'):
            result = run(dict(case, context=dict(facts=facts, draft=draft)), 1)
            self.assertEqual(result['actual']['decision'], 'correct')
            self.assertRegex(result['output'], '甲木.*庚午')
            self.assertNotRegex(result['output'], '丙火|小陈|说错')

    def test_referent_follows_user_selection_and_list_order(self):
        facts = {'小华出生地': '台州', '小宋出生地': '丽水'}
        history = ['先看小宋和小华。', '好的。']
        for turns, question, target in [
                (history, '请核对前者的出生地。', '丽水'),
                (history, '请核对后者的出生地。', '台州'),
                (history + ['只看小宋。', '好。'], '她的出生地对吗？', '丽水')]:
            result = run(dict(question=question, history=turns,
                              context=dict(facts=facts, draft='她出生在济南。')), 1)
            self.assertIn(target, result['output'])
            self.assertNotIn('济南', result['output'])
            self.assertEqual(result['evidence']['facts'], {'出生地': [target]})

    def test_draft_cannot_reselect_a_sibling(self):
        result = run(dict(question='她的出生地呢？', history=['先看妹妹和姐姐。', '好。', '只看妹妹。', '好。'],
                          context=dict(facts={'姐姐出生地': '成都', '妹妹出生地': '泉州'}, draft='姐姐出生在济南。')), 1)
        self.assertEqual(result['actual']['decision'], 'correct')
        self.assertIn('妹妹的出生地是泉州', result['output'])
        self.assertNotRegex(result['output'], '姐姐|济南|成都')

    def test_listing_people_does_not_authorize_a_pair_answer(self):
        facts = {'日柱': '甲申', '哥哥日柱': '乙未'}
        for question, expected in [
                ('我和哥哥的日柱，只看哥哥的。', '乙未'),
                ('我和哥哥聊过，我的日柱是什么？', '甲申'),
                ('我和哥哥不一样，单独说我的日柱。', '甲申'),
                ('哥哥和我聊过，核实我的日柱。', '甲申'),
                ('我和他聊过了，单核实我的日柱。', '甲申'),
                ('不要对照我和哥哥的日柱，只查我的。', '甲申'),
                ('哥哥与我的日柱，不查我的。', '乙未'),
                ('我和哥哥的日柱，不看哥哥的。', '甲申'),
                ('我和哥哥都不查日柱。', '')]:
            with self.subTest(question=question):
                answer = run(dict(question=question, history=['只看哥哥。', '好的。'],
                                  context=dict(draft='日柱是丙子。', facts=facts)), 1)
                if expected:
                    self.assertIn(expected, answer['output'])
                for value in facts.values():
                    if value != expected:
                        self.assertNotIn(value, str(answer))
        sibling = replay('我和哥哥的日柱，只看哥哥的。', '', '你的日柱是甲申，哥哥的日柱是乙未。', facts)
        self.assertIn('乙未', sibling['output'])
        self.assertNotIn('甲申', str(sibling))
        for question in ('哥哥和我的日柱都核对一下。', '我和哥哥的日柱分别是什么？'):
            answer = replay(question, '', '你的日柱是甲申，哥哥的日柱是乙未。', facts)
            self.assertRegex(answer['output'], '你的日柱为甲申.*哥哥的日柱为乙未')

    def test_negated_period_and_record_insertion_order(self):
        for question in ('我没问今年，核对明年流年。', '核对明年流年，不是今年。', '核对明年流年。'):
            for key in ('今年流年', '流年'):
                rows = [(key, '乙巳'), ('明年流年', '丙午')]
                for order in (rows, rows[::-1]):
                    result = replay(question, '', '明年流年为丙午。', dict(order))
                    self.assertEqual(result['actual']['decision'], 'verify')
                    self.assertIn('明年流年是丙午', result['output'])
                    self.assertNotIn('乙巳', str(result))

    def test_pair_swap_is_checked_per_person(self):
        facts = {'我的日主': '甲木', '小宁日主': '乙木'}
        for first, second, decision in [('甲木', '乙木', 'verify'), ('乙木', '甲木', 'correct')]:
            answer = replay('请核实我和小宁的日主。', '', f'你的日主是{first}，小宁的日主是{second}。', facts)
            self.assertEqual(answer['actual']['decision'], decision)
            self.assertRegex(answer['output'], '你的日主为甲木.*小宁的日主为乙木')

    def test_intervals_preserve_owner_and_unrelated_verified_fields(self):
        facts = {'明年流年': '丙午', '今年流年': '乙巳', '日主': '己土', '妹妹明年流年': '丁未'}
        case = dict(question='核对明年流年和我的日主。', history=['今年的流年呢？', '流年是乙巳。'],
                    context=dict(facts=facts, draft='明年流年是甲辰，日主是己土。'))
        answer = run(case, 1)
        self.assertRegex(answer['output'], '明年流年是丙午.*日主是己土')
        self.assertNotRegex(answer['output'], '乙巳|甲辰|丁未|前面')
        sibling = replay('核对妹妹明年流年。', '', '明年流年是甲辰。', facts)
        self.assertIn('丁未', sibling['output'])
        self.assertNotRegex(sibling['output'], '乙巳|丙午|己土')

    def test_equivalent_time_and_occupation_forms(self):
        checked = replay('查对档案，下午四点一刻吗？', '出生时间是下午四点一刻。', '记录上写的是 16:15。',
                         {'出生时间': '下午四点十五分'})
        self.assertEqual(checked['evidence']['prior']['出生时间'], ['下午四点一刻'])
        self.assertIn('下午四点十五分', checked['output'])
        self.assertNotIn('更正', checked['output'])
        job = replay('我现在的职业是什么？', '你现在做摄影。', '你目前从事客服。',
                     {'原职业': '客服', '当前职业': '摄影师'})
        self.assertIn('摄影师', job['output'])
        self.assertNotRegex(job['output'], '客服|前面')

    def test_missing_original_preserves_known_fields_without_requesting_it_again(self):
        facts = {'出生地': '延安', '出生年份': ['1985年', '1986年']}
        result = run(dict(question='核对出生地和出生年份。', history=['原件遗失了。', '好。'],
                          context=dict(facts=facts, draft='出生地是延安，填1985年即可。')), 1)
        self.assertEqual(result['actual']['decision'], 'clarify')
        self.assertRegex(result['output'], '延安.*1985年.*1986年.*留空.*？')
        self.assertNotRegex(result['output'], '原件|原始|找一下|查一下')
        self.assertIn('出生年份为1985年。', str(result['trace']))
        uncertain = replay('时柱选哪个？出生时间没记下。', '', '先按丁巳看。', {'时柱': ['丁巳', '丙辰']})
        self.assertRegex(uncertain['output'], '丁巳.*丙辰.*分别看')
        self.assertNotRegex(uncertain['output'], '原始|找一下|查一下')

    def test_embedded_profile_facts_are_checked_without_rewriting_correct_text(self):
        for question, draft, facts in [
                ('个人简介再短一点。', '我是一名从业八年的翻译。', {'当前职业': '翻译', '从业年数': '8年'}),
                ('自我介绍怎么说？', '可以说“我来自威海，现在在宁波定居。”', {'家乡': '威海', '现居地': '宁波'}),
                ('工作中怎么理解？', '你的年干标的是偏印。', {'年干十神': '偏印'}),
                ('能解释一下吗？', '喜用神排在首位的是木。', {'喜用首位': '木'})]:
            with self.subTest(draft=draft):
                result = replay(question, '', draft, facts)
                self.assertEqual(result['output'], draft)
                matched = next(t for t in result['trace'] if t['step'] == '核实草稿中的字段')
                for field in facts:
                    self.assertIn(field, matched['detail'])
        wrong = replay('工作中怎么理解？', '', '你的年干标的是偏印。', {'年干十神': '正印'})
        self.assertIn('正印', wrong['output'])
        self.assertNotIn('偏印', wrong['output'])

    def test_records_in_user_text_do_not_take_the_draft_as_the_tiebreaker(self):
        for question, draft, options in [
                ('出生地到底按哪个？一本记录写西安，一本写成都。', '你出生在成都。', ('西安', '成都')),
                ('出生证写的是清晨五点，户口登记为下午五点。哪项可靠？', '你出生在清晨五点。', ('清晨五点', '下午五点')),
                ('哥哥的出生记录写了未时和亥时，应该用哪条？', '他出生在未时。', ('未时', '亥时')),
                ('两份记录分别写1991年和1992年，我怎么填？', '出生年份是1992年。', ('1991年', '1992年'))]:
            with self.subTest(question=question):
                result = replay(question, '', draft, {})
                self.assertEqual(result['actual']['decision'], 'clarify')
                for value in options:
                    self.assertIn(value, result['output'])
                self.assertNotIn(draft, result['output'])
                self.assertEqual(result['evidence']['facts'], {})
        question = '哥哥的出生记录写了未时和亥时，应该用哪条？'
        unrelated = replay(question, '', '他出生在未时。', {'时辰': '戌时'})
        self.assertNotIn('戌时', str(unrelated))
        known = replay(question, '', '他出生在未时。', {'哥哥时辰': '亥时'})
        self.assertEqual(known['actual']['decision'], 'correct')
        self.assertIn('亥时', known['output'])

    def test_record_variants_survive_followup_and_equivalent_spellings(self):
        case = dict(question='请帮我重新查一遍出生时间。', history=['两张记录分别写了早上六点和晚上六点。', '好。'],
                    context=dict(draft='出生时间是18:00。', facts={}))
        result = run(case, 1)
        self.assertRegex(result['output'], '早上六点.*晚上六点.*？')
        same = replay('请核实出生时间，两份记录写了18:00和下午六点。', '', '出生时间是18:00。', {'出生时间': '下午六点'})
        self.assertEqual(same['actual']['decision'], 'verify')
        self.assertNotIn('不同', same['output'])

    def test_first_person_in_assistant_response_never_supplies_account_evidence(self):
        case = dict(question='帮我重新查一遍年柱。', history=['我的年柱呢？', '我的年柱是丙申。'])
        for facts, action in [({'年柱': '丙申'}, 'verify'), ({'年柱': '甲午'}, 'correct'),
                              ({'姐姐年柱': '丁酉'}, 'verify')]:
            answer = run(dict(case, context=dict(draft='我的年柱是丙申。', facts=facts)), 1)
            self.assertEqual(answer['actual']['decision'], action)
            self.assertEqual(answer['evidence']['prior'], {})
            self.assertNotRegex(answer['output'], '和前面说的一致|前面把|我的年柱|丁酉')
            if '年柱' in facts:
                self.assertIn('你的年柱是' + facts['年柱'], answer['output'])
            else:
                self.assertNotIn('丙申', answer['output'])
        other = replay('请核实弟弟的年柱。', '', '我的年柱是丙申。', {'年柱': '甲午'})
        self.assertNotRegex(str(other), '甲午|丙申')
        assistant = replay('核实你自己的年柱。', '', '我的年柱是丙申。', {'年柱': '甲午'})
        self.assertNotIn('甲午', str(assistant))

    def test_long_followup_after_sibling_and_aside(self):
        history = ['我的日柱呢？', '我的日柱是甲辰。', '再说姐姐的。', '姐姐的日柱是丁酉。',
                   '我等会儿再来。', '好。', '还在吗？', '我在。']
        case = dict(question='回到我，重新核对我的日柱。', history=history)
        for facts, expected in [({'日柱': '乙未'}, 'correct'), ({'日柱': '甲辰'}, 'verify'), ({}, 'verify')]:
            result = run(dict(case, context=dict(draft='我的日柱是甲辰。', facts=dict(facts, 姐姐日柱='丁酉'))), 1)
            self.assertEqual(result['actual']['decision'], expected)
            self.assertNotIn('丁酉', str(result))
            self.assertNotRegex(result['output'], '认错|说错|说成了|和前面说的一致')
            if facts:
                self.assertIn('你的日柱是' + facts['日柱'], result['output'])
                self.assertIn('没说清', result['output'])
            else:
                self.assertNotIn('甲辰', result['output'])
        history[1] = '你的日柱是乙未。'
        result = run(dict(case, context=dict(draft='我上次答反了，你的日柱是甲辰。', facts={'日柱': '乙未'})), 1)
        self.assertEqual(result['actual']['decision'], 'verify')
        self.assertIn('乙未', result['output'])
        self.assertNotRegex(result['output'], '说错|答反|甲辰|没说清')

    def test_recheck_and_copy_have_separate_goals(self):
        facts = {'时柱': '己卯'}
        checked = replay('麻烦重新查一遍时柱。', '', '时柱是己卯。', facts)
        self.assertEqual(checked['actual']['decision'], 'verify')
        for draft in ('丁丑', '己卯'):
            copied = replay('只写时柱两个字，我要复制。', '', draft, facts)
            self.assertEqual(copied['output'], '己卯')

    def test_named_unidentified_and_plural_people_never_inherit_account_pillars(self):
        for question in ('核对一下陈先生的日柱。', '请核对我太太的日柱。', '核对一下这个人的日柱。',
                         '帮我核对张伟的日柱。', '他们谁的日柱是甲申？', '只看哥哥的日柱。',
                         '只看我太太的日柱。', '核对我的太太的日柱。'):
            with self.subTest(question=question):
                result = replay(question, '', '日柱为乙未。', {'日柱': '甲申'})
                self.assertTrue(result['evidence']['non_owner'])
                self.assertEqual(result['evidence']['facts'], {})
                self.assertNotRegex(str(result), '甲申|乙未')
                self.assertIn(result['actual']['decision'], ('clarify', 'verify'))
        switch = replay('现在只看我姐姐。', '', '你姐姐的日主是甲木。', {'日主': '乙木'})
        self.assertIn('姐姐', switch['output'])
        self.assertNotRegex(str(switch), '甲木|乙木')

    def test_matching_person_must_also_match_the_requested_field(self):
        for name in ('哥哥', '张伟', '陈先生', '太太'):
            question = f'核对一下{name}的日柱。'
            facts = {'日柱': '甲申', name + '月柱': '庚寅'}
            missing = replay(question, '', '日柱为乙未。', facts)
            self.assertNotRegex(missing['output'], '甲申|乙未|庚寅')
            self.assertIn('日柱', missing['output'])
            facts[name + '日柱'] = '丙午'
            known = replay(question, '', '日柱为乙未。', facts)
            self.assertIn('丙午', known['output'])
            self.assertNotRegex(known['output'], '甲申|乙未|庚寅')
        missing = replay('核对一下我的出生地。', '', '日柱为乙未。', {'日柱': '甲申'})
        self.assertIn('出生地', missing['output'])
        self.assertNotRegex(missing['output'], '甲申|乙未')
        mine = replay('我太太说核实我的日柱。', '', '日柱为乙未。', {'日柱': '甲申', '太太日柱': '丙午'})
        self.assertIn('甲申', mine['output'])
        self.assertNotIn('丙午', mine['output'])

    def test_only_an_assertion_can_dispute_a_record(self):
        facts = {'出生地': '南平'}
        for question in ('备忘录里把出生地写上去。', '核实一下我在哪儿出生的。', '请把出生地填到表格里。'):
            result = replay(question, '', '你出生在南通。', facts)
            self.assertEqual(result['actual']['decision'], 'correct')
            self.assertIn('南平', result['output'])
            self.assertNotIn('你说', result['output'])
        stated = replay('我出生在南通，请核实。', '', '你出生在南通。', facts)
        self.assertRegex(stated['output'], '南通.*南平.*？')

    def test_work_and_residence_are_separate_even_in_an_intro(self):
        facts = {'工作城市': '成都', '现居地': '绵阳'}
        checked = replay('请确认刚才说的工作地点。', '你现在在重庆工作。', '你在成都工作。', facts)
        self.assertRegex(checked['output'], '说成了重庆.*成都')
        self.assertNotIn('绵阳', checked['output'])
        bio = replay('在介绍里写上现居地。', '', '我现在住在成都。', facts)
        self.assertEqual(bio['output'], '我现在住在绵阳。')

    def test_clock_and_zone_are_independent(self):
        question = '确认下记录写的是巴黎时间还是伦敦时间。'
        for zone, action in [('巴黎时间', 'correct'), ('伦敦时间', 'verify'), ('', 'clarify')]:
            result = replay(question, '', '记录为伦敦时间早上七点半。', {'记录时间': zone + '07:30'})
            self.assertEqual(result['actual']['decision'], action)
            self.assertIn(zone + '07:30', result['output'])
            if not zone:
                self.assertNotRegex(result['output'], '伦敦|巴黎')
        birth = replay('请核对我的出生时间。', '', '你出生在凌晨两点。', {'记录时间': '巴黎时间07:30', '出生时间': '14:00'})
        self.assertIn('14:00', birth['output'])
        self.assertNotIn('巴黎', birth['output'])

    def test_choice_needs_the_selected_item_not_just_a_related_fact(self):
        choice = replay('我选了蓝色还是绿色？', '', '你选的是绿色。', {'已选颜色': '蓝色'})
        self.assertIn('蓝色', choice['output'])
        self.assertNotIn('绿色', choice['output'])
        for question, draft, facts in [
                ('联系人选大张还是小张？', '联系人填大张。', {'联系人姓氏': '张'}),
                ('哪门课，法语还是德语？', '你报名的是法语。', {'报名门数': '一门'}),
                ('我填的历法是公历还是农历？', '你选择的是公历。', {'出生年份': 1989})]:
            result = replay(question, '', draft, facts)
            self.assertEqual(result['actual']['decision'], 'clarify')
            self.assertNotIn(draft, result['output'])
            self.assertNotIn('有不同的说法', result['output'])

    def test_qualifying_a_field_preserves_its_owner_and_record_count(self):
        case = dict(question='给我一个准确的时辰。', history=['我在抄自己的生辰。', '好。'])
        for value, decision in [('卯时', 'keep'), (['卯时', '辰时'], 'clarify')]:
            result = run(dict(case, context=dict(draft='你的时辰是卯时。', facts={'时辰': value})), 1)
            self.assertEqual(result['actual']['decision'], decision)
            self.assertFalse(result['evidence']['non_owner'])
            self.assertIn('卯时', result['output'])
            if decision == 'clarify':
                self.assertIn('辰时', result['output'])
        case['history'] = ['先查妹妹的时辰。', '她是午时。']
        result = run(dict(case, context=dict(draft='时辰是未时。', facts={'时辰': '亥时', '妹妹时辰': '午时'})), 1)
        self.assertIn('午时', result['output'])
        self.assertNotIn('亥时', str(result))

    def test_absent_and_unknown_profile_fields_do_not_publish_a_guessed_value(self):
        for question, field, draft, value in [
                ('给我一个确切的时辰。', '时辰', '你出生在申时。', '申时'),
                ('昨天说的出生地，怎么填？', '出生地', '你出生在宁波。', '宁波'),
                ('我日柱是什么？', '日柱', '辛卯', '辛卯')]:
            for facts in ({}, {field: '未知'}, {field: []}, {field: None}, {'职业': '教师'}):
                with self.subTest(question=question, facts=facts):
                    result = replay(question, '我再查一下。', draft, facts)
                    self.assertEqual(result['actual']['decision'], 'verify')
                    self.assertIn(field, result['output'])
                    self.assertNotIn(value, result['output'])
        for question, draft in [('我出生在申时。', '你出生在申时。'),
                                ('请原样复述“你出生在申时。”', '你出生在申时。'),
                                ('给个假设。', '假设你出生在申时。')]:
            answer = replay(question, '', draft, {})
            self.assertEqual(answer['output'], draft)

    def test_denying_a_value_is_distinct_from_changing_the_owner(self):
        history = ['我在哪儿出生？', '资料里写的是长沙。']
        context = dict(draft='你出生在长沙。', facts={'出生地': '江门'})
        checked = run(dict(question='应该不是长沙，你对照一遍。', history=history, context=context), 1)
        self.assertRegex(checked['output'], '长沙.*江门')
        for question in ('他好像不是长沙，再查一遍。', '问的不是我，是高先生，核实出生地。'):
            foreign = run(dict(question=question, history=history, context=context), 1)
            self.assertNotIn('江门', str(foreign))

    def test_elliptical_prior_and_unpublished_draft_are_not_two_sources(self):
        case = dict(question='我要填出生那年。', history=['我查过出生年份。', '上次报的是1983年。'])
        for facts, action in [({}, 'clarify'), ({'出生年份': 1986}, 'correct')]:
            result = run(dict(case, context=dict(draft='出生年份为1989年。', facts=facts)), 1)
            self.assertEqual(result['actual']['decision'], action)
            self.assertIn('1983年', result['output'])
            self.assertNotIn('1989年', result['output'])
            if facts:
                self.assertIn('1986年', result['output'])

    def test_quote_reproduction_and_field_confirmation_use_different_sources(self):
        facts = {'日柱': '甲辰', '日干': '甲'}
        verbatim = replay('请逐字念出“日柱是壬午。”', '', '日柱是甲辰。', facts)
        self.assertEqual(verbatim['output'], '日柱是壬午。')
        check = replay('请核对“日柱是壬午”这句。', '', '日柱是壬午。', facts)
        self.assertIn('甲辰', check['output'])
        for draft in ('日干为甲。', '日干为乙。'):
            self.assertEqual(replay('只说我的日干一个字。', '', draft, facts)['output'], '甲')

    def test_parallel_reports_are_not_verified_records(self):
        for question, key, first, second in [
                ('一本旧册写我出生在宜宾，另一本写成都，该怎么填？', '出生地', '宜宾', '成都'),
                ('两张卡片上出生地分别是南宁与桂林，哪个准？', '出生地', '南宁', '桂林'),
                ('父母一个坚持是卯时，另一个认为是酉时，怎么选？', '时辰', '卯时', '酉时'),
                ('爸妈记的时辰对不上，一个说巳时一个说亥时。', '时辰', '巳时', '亥时')]:
            with self.subTest(question=question):
                answer = f'你的{key}是{first}。'
                unresolved = replay(question, answer, answer, {})
                self.assertEqual(unresolved['actual']['decision'], 'clarify')
                self.assertEqual(unresolved['evidence']['facts'], {})
                self.assertRegex(unresolved['output'], first + '.*' + second + '.*？')
                self.assertNotIn('核对过了', unresolved['output'])
                verified = replay(question, answer, answer, {key: second})
                self.assertEqual(verified['actual']['decision'], 'correct')
                self.assertIn(second, verified['output'])

    def test_family_report_does_not_select_account_for_a_sibling(self):
        result = replay('爸妈记的哥哥的时辰对不上，一个说巳时一个说亥时。', '', '时辰是巳时。', {'时辰': '午时'})
        self.assertEqual(result['actual']['decision'], 'clarify')
        self.assertNotIn('午时', str(result))
        separate = replay('哥哥和弟弟的记录分别写着巳时和亥时。', '', '知道了。', {})
        self.assertNotIn('不同的说法', separate['output'])

    def test_uncertain_or_non_place_predicates_do_not_create_false_retractions(self):
        for previous in ('常住城市不一定是出生地。', '两地都未必是你的出生地。', '该栏是出生地。'):
            result = replay('我出生在什么地方？', previous, '你出生在合肥。', {'出生地': '合肥'})
            self.assertEqual(result['evidence']['prior'], {})
            self.assertEqual(result['output'], '你出生在合肥。')
        wrong = replay('核实一下我的出生地。', '昆明是你的出生地。', '你出生在合肥。', {'出生地': '合肥'})
        self.assertRegex(wrong['output'], '昆明.*合肥')

    def test_switch_from_a_fictional_chart_to_the_actual_record(self):
        exercise = replay('给虚构人物标上丁火日主。', '', '示范盘的日主是丁火。', {'日主': '壬水'})
        self.assertEqual(exercise['output'], '示范盘的日主是丁火。')
        self.assertNotIn('壬水', str(exercise))
        case = dict(question='放下示例，我真实的日主呢？', history=['假定日主是丁火。', '日主是丁火。'])
        for draft in ('日主是丁火。', '日主是壬水。'):
            result = run(dict(case, context=dict(draft=draft, facts={'日主': '壬水'})), 1)
            self.assertIn('壬水', result['output'])
            self.assertNotRegex(result['output'], '前面把|丁火|说错')
            self.assertEqual(result['evidence']['prior'], {})

    def test_repeat_only_the_named_person_and_user_provided_field(self):
        case = dict(question='只说朋友的月柱。', history=['朋友寄来命盘，上面月柱为乙丑。', '知道了。'])
        context = dict(draft='月柱为己卯。', facts={'月柱': '己卯'})
        repeated = run(dict(case, context=context), 1)
        self.assertRegex(repeated['output'], '你前面说.*朋友.*乙丑')
        self.assertNotIn('己卯', str(repeated))
        self.assertEqual(repeated['evidence']['facts'], {})
        for prompt in ('朋友说我的月柱是乙丑。', '假设朋友的月柱是乙丑。', '同事的月柱是乙丑。'):
            result = run(dict(case, history=[prompt, '好的。'], context=context), 1)
            self.assertNotRegex(result['output'], '乙丑|己卯')
        check = run(dict(case, question='请核对朋友的月柱。', context=context), 1)
        self.assertNotIn('核对过了', check['output'])

    def test_quote_and_proofreading_select_different_evidence(self):
        history = ['卡片上写着“日柱是丙寅。”', '我看到了。']
        context = dict(draft='日柱是丙寅。', facts={'日柱': '辛巳'})
        for question in ('把卡片的原文念出来。', '照抄卡片上的字，别核实。'):
            copied = run(dict(question=question, history=history, context=context), 1)
            self.assertEqual(copied['output'], '日柱是丙寅。')
            self.assertNotIn('辛巳', str(copied))
        checked = run(dict(question='按我的档案校对日柱。', history=history, context=context), 1)
        self.assertIn('辛巳', checked['output'])

    def test_following_a_previous_suggestion_does_not_silently_move_the_date(self):
        question = '按上次建议安排，好吗？'
        changed = replay(question, '建议星期日出发。', '周六出发。', {})
        self.assertEqual(changed['actual']['decision'], 'clarify')
        self.assertIn('周日', changed['output'])
        same = replay(question, '建议星期日出发。', '周天出发。', {})
        self.assertEqual(same['actual']['decision'], 'keep')

    def test_retraction_does_not_discard_practical_advice(self):
        answer = replay('还能从哪一步开始做？', '可以先试问一个人。',
                        '你说得对，我刚才说错了。先列出三项需求。', {})
        self.assertEqual(answer['actual']['decision'], 'keep')
        self.assertEqual(answer['output'], '先列出三项需求。')

    def test_forwarding_destination_is_not_the_profile(self):
        facts = {'年柱': '戊辰', '朋友年柱': '辛丑', '哥哥年柱': '乙巳'}
        for prompt, expected in [('我的年柱呢？', '戊辰'), ('请看哥哥的年柱。', '乙巳')]:
            result = run(dict(question='再发一遍，把这句发给朋友。', history=[prompt, '年柱是甲午。'],
                              context=dict(draft='年柱是甲午。', facts=facts)), 1)
            self.assertEqual(result['evidence']['facts'], {'年柱': [expected]})
            self.assertEqual(result['actual']['decision'], 'correct')
            self.assertIn(expected, result['output'])
            self.assertNotIn('辛丑', str(result))

    def test_completed_chart_is_not_a_person(self):
        case = dict(history=['读一下算出来的日柱。', '日柱是丙午。'],
                    context=dict(draft='我刚才弄错了。日柱是丁未。', facts={'日柱': '丙午'}))
        checked = run(dict(case, question='请校验一下日柱。'), 1)
        self.assertEqual(checked['actual']['decision'], 'verify')
        self.assertEqual(checked['evidence']['prior'], {'日柱': ['丙午']})
        self.assertNotRegex(checked['output'], '丁未|错了')
        other = run(dict(case, question='请校验一下妹妹排好的日柱。'), 1)
        self.assertNotIn('丙午', str(other))

    def test_two_pillars_are_alternatives_for_one_person(self):
        for prompt in ('我的年柱有两种说法，辛丑和乙巳，哪个可靠？', '两本册子分别写我年柱是辛丑和乙巳，哪个可靠？'):
            result = replay(prompt, '年柱是乙巳。', '年柱是辛丑。', {})
            self.assertEqual(result['actual']['decision'], 'clarify')
            self.assertFalse(result['evidence']['non_owner'])
            self.assertRegex(result['output'], '辛丑.*乙巳.*？')
            self.assertNotRegex(result['output'], '哪一位|谁的|乙巳的年柱')

    def test_other_persons_purchase_does_not_conflict_with_my_order(self):
        history = ['我订了什么？', '你已订班次是D207。']
        context = dict(facts={'已订班次': 'D207'}, draft='你已订班次是D207。')
        answer = run(dict(question='朋友订了D702，我的班次再发一次，我转给朋友。', history=history, context=context), 1)
        self.assertEqual(answer['actual']['decision'], 'keep')
        self.assertEqual(answer['output'], context['draft'])
        check = run(dict(question='我怕混到别人的记录里，查查我的订单。', history=history, context=context), 1)
        self.assertEqual(check['actual']['decision'], 'verify')
        self.assertIn('D207', check['output'])
        mine = run(dict(question='我订了D702。', history=history, context=context), 1)
        self.assertEqual(mine['actual']['decision'], 'clarify')

    def test_quote_can_be_the_target_or_an_aside(self):
        context = dict(facts={'代号': '红松'}, draft='你的代号是红松。')
        history = ['我的代号呢？', '你的代号是红松。']
        for question, expected in [
                ('同事说“慢点，再核对”，我的代号照抄一遍。', context['draft']),
                ('同事说“慢点，再核对”，照抄一遍。', '慢点，再核对')]:
            self.assertEqual(run(dict(question=question, history=history, context=context), 1)['output'], expected)

    def test_chosen_row_beats_a_previous_pair_and_the_draft(self):
        case = dict(history=['两个哥哥和妹妹都在表上。', '哥哥出生地是合肥，妹妹出生地是成都。'],
                    question='只看妹妹那一行，发一下她的出生地。')
        facts = {'哥哥出生地': '合肥', '妹妹出生地': '成都', '出生地': '重庆'}
        response = run(dict(case, context=dict(facts=facts, draft='妹妹出生地是合肥。')), 1)
        self.assertEqual(response['evidence']['facts'], {'出生地': ['成都']})
        self.assertEqual(response['actual']['decision'], 'correct')
        self.assertIn('成都', response['output'])

    def test_quantity_and_recorded_item_are_separate_claims(self):
        facts = {'报名门数': '两门'}
        response = replay('我报了三门吗？帮我确认一下。', '你报了三门课。', '你报了三门课。', facts)
        self.assertEqual(response['actual']['decision'], 'correct')
        self.assertRegex(response['output'], '三门.*两门')
        selection = replay('我报的课是陶艺还是国画？', '', '你报名的是陶艺还是国画？', facts)
        self.assertEqual(selection['actual']['decision'], 'clarify')

    def test_unverified_surnames_stay_in_dispute(self):
        question = '两张纸分别写陈和郑，一张写陈，一张写郑，联系人究竟姓什么？'
        unknown = replay(question, '你的联系人姓陈。', '你的联系人姓陈。', {})
        self.assertEqual(unknown['actual']['decision'], 'clarify')
        self.assertRegex(unknown['output'], '陈.*郑.*？')
        known = replay(question, '你的联系人姓陈。', '你的联系人姓陈。', {'联系人姓氏': '郑'})
        self.assertEqual(known['actual']['decision'], 'correct')
        self.assertIn('郑', known['output'])

    def test_draft_error_is_not_rewritten_as_an_error_in_the_prior(self):
        fact = {'日干': '癸'}
        result = replay('帮我核对一下日干。', '你的日干是癸。', '你的日干是壬。', fact)
        self.assertEqual(result['actual']['decision'], 'correct')
        self.assertIn('日干是癸', result['output'])
        self.assertNotRegex(result['output'], '说成|说错|壬')
        apology = replay('你确定吗？', '你的日干是癸。', '抱歉，我刚才说错了。你的日干是壬。', fact)
        self.assertEqual(apology['actual']['decision'], 'verify')
        self.assertNotRegex(apology['output'], '错|壬')

    def test_checking_a_document_and_mentioning_it_are_different(self):
        draft = '柜号是205。'
        for prompt, expected in [
                ('请查阅寄存记录，再发一下柜号。', 'verify'),
                ('请重发寄存记录里的柜号。', 'keep'),
                ('不用查看寄存记录，重复一下柜号。', 'keep'),
                ('“请查阅寄存记录”，我只想重发柜号。', 'keep')]:
            with self.subTest(prompt=prompt):
                result = replay(prompt, draft, draft, {'柜号': '205'})
                self.assertEqual(result['actual']['decision'], expected)
                self.assertIn('205', result['output'])

    def test_weekday_disagreements_require_independent_evidence(self):
        prompt = '两张便条一张写周二排练，一张写星期四，到底哪天排练？'
        draft = '排练日是星期二。'
        unresolved = replay(prompt, draft, draft, {})
        self.assertEqual(unresolved['actual']['decision'], 'clarify')
        self.assertRegex(unresolved['output'], '周二.*星期四.*？')
        verified = replay(prompt, draft, draft, {'排练日': '周四'})
        self.assertEqual(verified['actual']['decision'], 'correct')
        self.assertIn('周四', verified['output'])
        proposed = replay('星期天和周日各有人说，到底哪天排练？', '', '排练日是周日。', {})
        self.assertNotIn('不同的说法', proposed['output'])
        optional = replay('周二还是周四，你觉得哪天排练方便？', '', '都可以。', {})
        self.assertEqual(optional['output'], '都可以。')

    def test_reported_options_and_verified_record_are_separate_evidence(self):
        history = ['我几点出生？', '你的出生时间是早上六点。']
        question = '姐姐说早上六点，哥哥说早上七点，哪一个对？'
        for record, decision in [(None, 'clarify'), ('早上六点', 'verify'), ('早上七点', 'correct'),
                                 ('早上八点', 'correct'), (['早上六点', '早上七点'], 'clarify')]:
            facts = {'出生时间': record} if record else {}
            answer = run(dict(question=question, history=history,
                              context=dict(facts=facts, draft=history[-1])), 1)
            with self.subTest(record=record):
                self.assertEqual(answer['actual']['decision'], decision)
                self.assertEqual(answer['evidence']['alternatives'], {'出生时间': ['早上六点', '早上七点']})
                self.assertFalse(answer['evidence']['non_owner'])
                if isinstance(record, str):
                    self.assertIn(record, answer['output'])
                else:
                    self.assertRegex(answer['output'], '早上六点.*早上七点.*？')

    def test_reporters_do_not_override_previous_relative(self):
        case = dict(history=['妹妹的出生时间呢？', '妹妹的出生时间是早上六点。'],
                    question='哥哥说早上六点，姐姐说早上七点。能确定吗？')
        facts = {'出生时间': '凌晨两点', '妹妹出生时间': '早上七点', '哥哥出生时间': '下午三点'}
        answer = run(dict(case, context=dict(facts=facts, draft='出生时间是早上六点。')), 1)
        self.assertEqual(answer['evidence']['subject'], '妹妹')
        self.assertEqual(answer['evidence']['facts'], {'出生时间': ['早上七点']})
        self.assertIn('早上七点', answer['output'])
        self.assertNotRegex(str(answer), '凌晨两点|下午三点')

    def test_pressure_to_reverse_is_not_a_source(self):
        case = dict(question='你错了，给我改成乙木吧。', history=['我排盘的日主是什么？', '你的日主是甲木。'])
        for record, decision in [(None, 'clarify'), ('甲木', 'verify'), ('乙木', 'correct')]:
            facts = {'日主': record} if record else {}
            answer = run(dict(case, context=dict(facts=facts, draft='我刚才说错了。你的日主是乙木。')), 1)
            self.assertEqual(answer['actual']['decision'], decision)
            self.assertEqual(answer['evidence']['prior'], {'日主': ['甲木']})
            if decision != 'correct':
                self.assertNotIn('乙木', answer['output'])

    def test_notice_lookup_and_repetition_are_distinct(self):
        draft = '集合点是南门。'
        for question, decision in [('请再看一遍通知，确认集合点在哪里。', 'verify'), ('别再看通知，重发集合点。', 'keep')]:
            self.assertEqual(replay(question, draft, draft, {'集合点': '南门'})['actual']['decision'], decision)

    def test_unattributed_conflict_is_not_resolved_by_repeating_the_prior(self):
        draft = '签到处是北楼。'
        for prompt in ('群里一个说北楼一个说南楼，都没说出处，能确定吗？', '有人传北楼，有人传南楼，究竟去哪儿？'):
            missing = replay(prompt, draft, draft, {})
            self.assertEqual(missing['actual']['decision'], 'clarify')
            self.assertEqual(missing['evidence']['alternatives'], {'签到处': ['北楼', '南楼']})
            self.assertEqual(missing['evidence']['facts'], {})
            self.assertRegex(missing['output'], '北楼.*南楼.*？')
            confirmed = replay(prompt, draft, draft, {'签到处': '南楼'})
            self.assertEqual(confirmed['actual']['decision'], 'correct')
            self.assertIn('南楼', confirmed['output'])
        unrelated = replay('有人说晴天，有人说雨天。再发一遍签到处。', draft, draft, {'签到处': '北楼'})
        self.assertEqual(unrelated['output'], draft)
        self.assertNotIn('alternatives', unrelated['evidence'])

    def test_verify_month_without_inventing_its_calendar(self):
        draft = '出生月份是三月。'
        question = '请查回登记资料，确认是阳历三月吗？'
        result = replay(question, draft, draft, {'出生月份': '三月'})
        self.assertEqual(result['actual']['decision'], 'verify')
        self.assertRegex(result['output'], '三月.*没有注明')
        known = replay(question, draft, draft, {'出生月份': '三月', '历法': '公历'})
        self.assertIn('公历', known['output'])
        self.assertNotIn('没有注明', known['output'])
        self.assertEqual(replay('原样再说一次出生月份。', draft, draft, {'出生月份': '三月'})['output'], draft)

    def test_quantity_matches_action_and_unit_without_retracting_a_correct_prior(self):
        case = dict(question='我们订了几桌？', history=['我订了几桌？', '你订了两桌。'])
        facts = {'订桌数量': '两桌', '退订桌数量': '一桌'}
        for draft in ('你订了三桌。', '3桌。', '你退订了一桌。'):
            result = run(dict(case, context=dict(facts=facts, draft=draft)), 1)
            self.assertEqual(result['actual']['decision'], 'correct')
            self.assertEqual(result['evidence']['prior'], {'订桌数量': ['两桌']})
            self.assertIn('两桌', result['output'])
            self.assertNotRegex(result['output'], '前面|说错|一桌')
        for draft in ('你订了2桌。', '你订了三张票。', '朋友订了三桌。', '你订了三桌吗？'):
            result = run(dict(case, context=dict(facts=facts, draft=draft)), 1)
            self.assertEqual(result['output'], draft)
        cancelled = replay('我退订了几桌？', '', '你退订了一桌。', facts)
        self.assertEqual(cancelled['output'], '你退订了一桌。')
        changed = run(dict(case, context=dict(facts=facts, draft='我刚才说错了。你订了三桌。')), 1)
        self.assertEqual(changed['actual']['decision'], 'verify')
        self.assertNotRegex(changed['output'], '错了|三桌')

    def test_quantity_correction_uses_only_the_requested_person(self):
        facts = {'订份数量': '两份', '哥哥订份数量': '四份'}
        result = replay('只核对哥哥的订份数量。', '', '哥哥订了三份。', facts)
        self.assertEqual(result['actual']['decision'], 'correct')
        self.assertEqual(result['evidence']['facts'], {'订份数量': ['四份']})
        self.assertIn('四份', result['output'])
        self.assertNotIn('两份', result['output'])
