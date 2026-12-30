"""Offline checks for the shared subject decision and the visible replay."""
import unittest

import learning_context as context


def history(*questions):
    return [line for q in questions for line in (q, '好。')]


class SubjectTests(unittest.TestCase):
    def test_same_turn_reference_needs_one_compatible_person(self):
        earlier = history('我姐今年工作运怎么样？')
        for q, kind, name, continuity in (
                ('我姐想问她不换岗、继续留任的话会怎样？', 'other', '姐姐', 'continue'),
                ('我哥也想问。先不看哥哥，接着讲我姐姐，能涨薪吗？', 'other', '姐姐', 'continue'),
                ('室友决定跟我创业，我俩合盘看看。', 'pair', '室友', 'switch'),
                ('我朋友也要创业，把我和她的八字放一起看。', 'pair', '朋友', 'switch')):
            with self.subTest(q=q):
                owner, change, _ = context.resolve_subject(q, earlier)
                self.assertEqual((owner.kind, owner.person, change), (kind, name, continuity))
        for q in ('我同事和我姐姐也要过来，把她和我的盘放一起看好吗？',
                  '我哥哥也要过来，把她和我的盘放一起看好吗？',
                  '我姐想知道她或我，谁更合适？',
                  '我弟跟我老公都在公司，他有机会升职吗？'):
            self.assertEqual(context.resolve_subject(q, [])[1], 'clarify')

    def test_explicit_chart_question_establishes_self(self):
        earlier = history('按我一人的盘看去异地创业顺不顺。')
        owner, change, _ = context.resolve_subject('继续只看我的盘，我会顺利吗？', earlier)
        self.assertEqual((owner.kind, change), ('self', 'continue'))

    def test_ambiguous_pronoun_blocks_personal_lookup_until_selected(self):
        for intro, name in [
            ('大姐与二姐的生日都填了吗？', '二姐'),
            ('我同事沈遥和董宁的出生地都登记了吗？', '董宁'),
            ('我有两个朋友，一个叫夏岚，一个叫叶欣。', '夏岚'),
            ('我表妹和堂妹的档案都在。', '堂妹'),
        ]:
            with self.subTest(intro=intro):
                earlier = history('先看我的事业。', intro, '等我接个电话。')
                q = '她今年的事业运怎么样？'
                self.assertEqual(context.resolve_subject(q, earlier)[1], 'clarify')
                self.assertTrue(context.non_owner(q, earlier))
                earlier += history(f'先看{name}。')
                owner, action, _ = context.resolve_subject(q, earlier)
                self.assertEqual((owner.person, action), (name, 'continue'))
                self.assertTrue(context.non_owner(q, earlier))

    def test_kinship_in_replay_and_profile_queries(self):
        earlier = history('看妹妹的感情。', '换成表妹的生日是几月几号？')
        result = context.run(dict(question='她的人际关系呢？', history=earlier), 1)
        self.assertEqual(result['actual'], dict(subject='other', continuity='continue'))
        self.assertEqual(result['evidence']['person'], '表妹')
        self.assertIn('表妹的人际关系', result['output'])
        self.assertEqual(context.resolve_subject('他明年呢？', earlier)[1], 'clarify')

    def test_background_description_is_not_a_name(self):
        background = '她整理展品时，为有折痕的画册登记编号。' * 30
        q = '只问妹妹。' + background + '回到开头，她今年的事业怎么样？'
        self.assertEqual(context.resolve_subject(q, [])[0].person, '妹妹')
        self.assertEqual(context.resolve_subject('明年呢？', history(q))[0].person, '妹妹')

    def test_interrupt_end_and_redirect(self):
        earlier = history('帮我表姐看工作。')
        q = '那明年呢？'
        pause = earlier + history('先别看了，等我接完电话再继续。')
        self.assertEqual(context.resolve_subject(q, pause)[0].person, '表姐')
        close = '今天就到这里，把盘都合上吧。'
        self.assertEqual(context.resolve_subject(close, earlier)[1], 'end')
        self.assertTrue(context.non_owner(q, earlier + history(close)))
        self.assertFalse(context.non_owner('不看两人的合盘了，单看我自己的事业。', earlier))

    def test_expired_subject_cannot_fall_back_to_account(self):
        earlier = history('先看我弟的事业。', *(['我接个电话。'] * 7))
        q = '回到刚才的事业，明年呢？'
        self.assertEqual(context.resolve_subject(q, earlier)[1], 'clarify')
        self.assertTrue(context.non_owner(q, earlier))
        self.assertFalse(context.non_owner('换回我自己的明年财运。', earlier))

    def test_personal_birthday_and_delegated_entry(self):
        for q in ('我生日快到了，帮我看未来一年。', '我上次在资料里留的生日对吗？'):
            with self.subTest(question=q):
                self.assertEqual(context.resolve_subject(q, [])[0].kind, 'self')
                self.assertFalse(context.non_owner(q, []))
        q = '帮我核对我填的出生地。'
        self.assertFalse(context.non_owner(q, history('先看表妹今年的工作。')))
        self.assertTrue(context.non_owner(q, history('我替表妹在资料里留了生日。')))
        self.assertTrue(context.non_owner('我妹妹在资料里留的生日对吗？', []))

    def test_correction_precedes_background_but_not_a_later_request(self):
        earlier = history('替姐姐看看今年的工作。')
        q = '说错了，刚才问转行的其实是我自己，我姐工作没变。'
        owner, action, _ = context.resolve_subject(q, earlier)
        self.assertEqual((owner.kind, action, owner.topic), ('self', 'switch', '转行'))
        self.assertFalse(context.non_owner(q, earlier))
        self.assertTrue(context.non_owner('只看我的姐姐今年的财运。', earlier))
        self.assertTrue(context.non_owner('之前问的是我本人，现在只看妈妈的财运。', earlier))
        self.assertTrue(context.non_owner('前面只看我的事业，现在改问妹妹的收入。', earlier))
        self.assertTrue(context.non_owner('我替姐姐填了生日，先查我填的内容。', []))
        self.assertEqual(context.resolve_subject('我说的是我自己，没让你查我妹。', earlier)[0].kind, 'self')

    def test_closed_topic_and_interrupted_topic(self):
        earlier = history('看我今年的财运。')
        close = '财运先说到这里吧，下一件事和家里有关。'
        self.assertEqual(context.resolve_subject(close, earlier)[1], 'end')
        self.assertTrue(context.non_owner(close, earlier))
        self.assertFalse(context.non_owner('别看本月，想按我的八字看明年。', earlier))
        for q in ['刚刚外面的雨停了。', '我和姐姐在两个城市工作。', '把上一句改为更委婉的说法。']:
            with self.subTest(question=q):
                self.assertEqual(context.resolve_subject(q, earlier)[0].kind, 'none')
        result = context.run(dict(question='再向后推两个月呢？',
                                  history=earlier + history('我插一句，简单点。')), 1)
        self.assertIn('财运', result['output'])
        self.assertIn('向后推两个月', result['output'])

    def test_same_topic_and_new_goal_are_independent(self):
        earlier = history('我哥今年考研的运气如何？')
        q = '换一位，同样的问题，看看我表弟。'
        owner, action, _ = context.resolve_subject(q, earlier)
        self.assertEqual((owner.person, action, owner.topic), ('表弟', 'switch', '考研'))
        result = context.run(dict(question='不说升职了，改看我是否适合带团队。',
                                  history=history('帮我看看我升职的机会。')), 1)
        self.assertIn('是否适合带团队', result['output'])
        self.assertNotIn('升职', result['output'])

    def test_partner_identity_and_unselected_pronoun(self):
        earlier = history('阿辰今年的工作运如何？')
        owner, action, _ = context.resolve_subject('把他和我的八字放一起比较。', earlier)
        self.assertEqual((owner.kind, owner.person, action), ('pair', '阿辰', 'switch'))
        pair = history('看看我和小乔的合盘，她喜欢我吗？')
        result = context.run(dict(question='她眼里的我是什么样？', history=pair), 1)
        self.assertIn('小乔', result['evidence']['person'])
        self.assertNotIn('、她', result['evidence']['person'])
        self.assertEqual(context.resolve_subject('合盘先放一放，单说我下个月的事业。', pair)[0].kind, 'self')
        group = history('我哥哥和我弟都想跳槽，两人都投了简历。')
        q = '他明年有机会吗？'
        self.assertEqual(context.resolve_subject(q, group)[1], 'clarify')
        self.assertTrue(context.non_owner(q, group))

    def test_same_turn_role_outweighs_a_trailing_pronoun(self):
        earlier = history('看我的工作运。')
        owner, action, _ = context.resolve_subject('换我姑姑，看看她最近的收入。', earlier)
        self.assertEqual((owner.person, action), ('姑姑', 'switch'))
        case = dict(question='之前那份八字是我叔叔的，我替他问事业。', history=earlier)
        result = context.run(case, 1)
        self.assertEqual(result['evidence']['person'], '叔叔')
        self.assertFalse(result['evidence']['profile_revision'])
        self.assertIn('叔叔', result['output'])

    def test_reporter_and_birth_record_owner(self):
        earlier = history('先排我的八字。')
        q = '家里刚核对过，我爸告诉我出生在辰时，重新排我的盘。'
        result = context.run(dict(question=q, history=earlier), 1)
        self.assertEqual(result['actual'], dict(subject='self', continuity='continue'))
        self.assertEqual(result['evidence']['birth_hour'], '辰时')
        self.assertFalse(result['evidence']['profile_revision'])
        for q, person in [('我爸说姐姐是卯时生的，重看她的盘。', '姐姐'),
                          ('我姐说我的生日填错了，先查她的出生地。', '姐姐')]:
            with self.subTest(question=q):
                self.assertEqual(context.resolve_subject(q, earlier)[0].person, person)
                self.assertTrue(context.non_owner(q, earlier))

    def test_birth_hour_belongs_to_its_clause(self):
        for facts in ('爸爸说我的时辰是卯时，哥哥的是未时。', '爸爸说哥哥是未时出生的，我的是卯时。'):
            with self.subTest(facts=facts):
                q = facts + '先看我自己下个月的工作运。'
                result = context.run(dict(question=q), 1)
                self.assertEqual(result['evidence']['birth_hour'], '卯时')
                self.assertTrue(result['evidence']['needs_birth_time'])
                self.assertFalse(result['evidence']['profile_revision'])
                self.assertNotIn('未时', result['output'])
                self.assertEqual(context.personal_birth_hour('那明年呢？', history(facts)), '卯时')
        for q in ('爸爸说哥哥是未时出生的，问我明年的收入。', '我说的不是寅时。', '我是卯时还是辰时？'):
            self.assertEqual(context.personal_birth_hour(q, []), '')

    def test_last_request_can_change_subject_after_a_birth_fact(self):
        for suffix in ('请看表姐明年的财运。', '我想问表姐，明年的财运如何？', '我想问表姐明年的财运。再看看吧。'):
            q = '父亲说我的生辰是午时，' + suffix
            with self.subTest(question=q):
                result = context.run(dict(question=q), 1)
                self.assertEqual(result['evidence']['person'], '表姐')
                self.assertEqual(result['evidence']['topic'], '财运')
                self.assertNotIn('birth_hour', result['evidence'])
                self.assertTrue(context.non_owner(q, []))

    def test_group_needs_one_choice_or_an_explicit_comparison(self):
        earlier = history('两个同事，一个叫何兰，一个叫刘芸。')
        for q in ('先看同事的工作。', '她的学业呢？', '先说其中一人的财运。'):
            with self.subTest(question=q):
                result = context.run(dict(question=q, history=earlier), 1)
                self.assertEqual(result['actual']['continuity'], 'clarify')
                for name in ('何兰', '刘芸'):
                    self.assertIn(name, result['output'])
                self.assertTrue(context.non_owner(q, earlier))
        self.assertEqual(context.resolve_subject('那就看她俩的合盘。', earlier)[0].kind, 'pair')
        self.assertEqual(context.resolve_subject('先说刘芸的。', earlier)[0].person, '刘芸')
        pair = history('先看我和搭档的合盘。')
        self.assertTrue(context.non_owner('单独说一个人的事业吧。', pair))
        self.assertFalse(context.non_owner('单独说我自己的事业吧。', pair))

    def test_resume_after_aside_and_reverse_pair_direction(self):
        earlier = history('给我侄女看一下考证的机会。', '我先去取个包裹。')
        result = context.run(dict(question='接着说，她明年能考证吗？', history=earlier), 1)
        self.assertIn('侄女', result['output'])
        self.assertIn('考证', result['output'])
        pair = history('看看我和发小的合盘。')
        for q, topic in [('我能帮到他吗？', '本人对发小'), ('他能帮到我吗？', '发小对本人')]:
            with self.subTest(question=q):
                result = context.run(dict(question=q, history=pair), 1)
                self.assertIn(topic, result['evidence']['topic'])
                self.assertEqual(context.resolve_subject(q, pair)[0].topic, '双方关系')

    def test_role_in_activity_topic_or_person(self):
        for question, person in [
            ('我准备收徒弟，想看自己的事业。', '本人'),
            ('我想看一下我的同事关系。', '本人'),
            ('子弟学校那边，我的事业运怎样？', '本人'),
            ('我想看我同事的事业运。', '同事'),
            ('先看我徒弟明年的学业运。', '徒弟'),
            ('弟弟明年能出师吗？', '弟弟'),
        ]:
            with self.subTest(question=question):
                self.assertEqual(context.resolve_subject(question, [])[0].person, person)
        result = context.run(dict(question='他适合换工作吗？', history=history('我舅和我姨父准备转行。')), 1)
        self.assertEqual(result['actual']['continuity'], 'clarify')
        self.assertIn('姨父', result['output'])

    def test_pair_direction_then_close_or_select_one(self):
        earlier = history('看看我和阿莹的合盘。', '我最难适应她哪一点？')
        for question, kind, action in [
            ('倒过来看，她能接受我吗？', 'pair', 'continue'),
            ('谁负责采购比较好？', 'pair', 'continue'),
            ('不用再算了，我们自己商量。', 'none', 'end'),
            ('只看我自己的收入。', 'self', 'switch'),
            ('请听我说，我的工作太不顺了。', 'none', 'switch'),
        ]:
            with self.subTest(question=question):
                owner, actual, _ = context.resolve_subject(question, earlier)
                self.assertEqual((owner.kind, actual), (kind, action))

    def test_pronoun_after_background(self):
        earlier = history('我家老三适合读艺术吗？', '嗯，就是在城南读书的那个。')
        result = context.run(dict(question='她以后有机会进剧团吗？', history=earlier), 1)
        self.assertEqual(result['actual'], dict(subject='other', continuity='continue'))
        self.assertIn('老三', result['output'])
        self.assertIn('进剧团', result['output'])

    def test_person_correction_keeps_goal_and_pair_roles(self):
        earlier = history('我妹妹考研怎么样？')
        for q, goal in [('说错了，要看的是姐姐。', '考研'), ('说错了，只看姐姐的财运。', '财运')]:
            result = context.run(dict(question=q, history=earlier), 1)
            self.assertEqual(result['evidence']['person'], '姐姐')
            self.assertEqual(result['evidence']['topic'], goal)
        pair = history('能看看我表弟和他未婚妻的合盘吗？')
        result = context.run(dict(question='只看我表弟的学业。', history=pair), 1)
        self.assertIn('表弟、未婚妻', result['trace'][1]['detail'])
        self.assertEqual(result['evidence']['person'], '表弟')

    def test_relative_titles_preserve_owner_across_lookup_and_followup(self):
        for title in ('师姐', '师弟', '师妹', '师兄', '干妈', '后妈', '继母', '大嫂', '岳父', '外婆', '舅妈', '伯父'):
            with self.subTest(title=title):
                first = f'我{title}明年的事业运怎么样？'
                for case in [dict(question=first), dict(question='那下个月呢？', history=history(first))]:
                    result = context.run(case, 1)
                    self.assertEqual(result['actual']['subject'], 'other')
                    self.assertEqual(result['evidence']['person'], title)
                    self.assertFalse(result['evidence']['profile_revision'])

    def test_unresolved_possessive_does_not_inherit_self(self):
        earlier = history('请看我这个月的财运。')
        for question in ['替我班主任看看下个月的财运', '我球友明年的财运怎么样？', '想问我许教练的命盘。']:
            with self.subTest(question=question):
                self.assertTrue(context.non_owner(question, earlier))
                self.assertEqual(context.resolve_subject(question, earlier)[1], 'clarify')

    def test_activity_and_background_person_are_not_the_owner(self):
        for q in [
            '我去办画展的运势好不好？', '我卖手作的财运呢？', '我过生日的运势怎么样？',
            '下周我跟哥哥去旅行，查查我的日运。', '我和小周合开网店，只看我个人的财运。',
        ]:
            with self.subTest(question=q):
                self.assertEqual(context.resolve_subject(q, [])[0].kind, 'self')
        for q in ['今日运动几小时？', '每日运费怎么算？', '周末的生日运行计划']:
            self.assertIsNone(context._PERSONAL_OUTLOOK.search(q))

    def test_finances_and_explicit_end(self):
        earlier = history('我今年的事业怎么样？')
        continuation = context.run(dict(question='那钱财方面呢？', history=earlier), 1)
        self.assertIn('钱财', continuation['output'])
        stopped = context.run(dict(question='我的事业就讲到这里，别往后推了。', history=earlier), 1)
        self.assertEqual(stopped['actual']['continuity'], 'end')
        self.assertFalse(stopped['evidence']['profile_revision'])
        self.assertFalse(context.non_owner('今年的讲到这里，往后看看明年。', earlier))

    def test_requester_does_not_own_a_named_reading(self):
        earlier = history('先看我本月的事业运。')
        for person, label in [('沈潇', '沈潇'), ('乔女士', '乔女士'), ('顾明远', '顾明远'),
                              ('我太太', '太太'), ('我的太太', '太太'), ('我的室友', '室友')]:
            for lead in ('请看看', '帮我看看', '我想知道', '麻烦你帮我算一下'):
                q = f'{lead}{person}下个月的财运怎么样？'
                with self.subTest(question=q):
                    view = context.run(dict(question=q, history=earlier), 1)
                    self.assertEqual(view['actual'], dict(subject='other', continuity='switch'))
                    self.assertEqual(view['evidence']['person'], label)
                    self.assertFalse(view['evidence']['profile_revision'])
                    self.assertEqual(context.resolve_subject('再往后一个月呢？', history(q))[0].person, label)

    def test_deictic_target_vs_omitted_owner(self):
        earlier = history('先讲我的工作运。')
        for text in ('帮忙算算这个人明年的运势。', '这位下个月的财运呢？', '他们谁的日柱是甲申？'):
            self.assertEqual(context.resolve_subject(text, earlier)[1], 'clarify')
        self.assertEqual(context.resolve_subject('那下个月呢？', earlier)[0].kind, 'self')
        self.assertEqual(context.resolve_subject('下个月周晓宁的财运如何？', earlier)[0].person, '周晓宁')

    def test_fact_author_and_owner_are_distinct(self):
        for text in ('林先生问我的日柱是什么？', '我太太说核实我的日柱。', '这里的日柱是甲申。', '下面的月柱写错了。'):
            self.assertIsNone(context.explicit_subject(text))
        self.assertEqual(context.explicit_subject('我问的是黎女士的日柱。').person, '黎女士')

    def test_dates_and_retrospective_phrases_are_not_subjects(self):
        for q in ('我想回过头再查查上个月的事业运。', '只看我跨年后三月份的财运。',
                  '过年之后的二月我的财运如何？', '想回顾一下这个月的工作运。'):
            with self.subTest(question=q):
                self.assertIsNone(context.explicit_subject(q))
                self.assertEqual(context.resolve_subject(q, [])[0].kind, 'self')
        for q, name in [('跨年之后的2月谢女士的运势如何？', '谢女士'),
                        ('请回头看看杜玥上个月的财运。', '杜玥'),
                        ('麻烦给我的客户余华看看明年的事业运。', '客户余华')]:
            with self.subTest(question=q):
                owner, _, _ = context.resolve_subject(q, [])
                self.assertEqual((owner.kind, owner.person), ('other', name))

    def test_events_supply_a_person_across_a_progress_update(self):
        for person, history_first, question, topic in [
            ('堂妹', '我堂妹刚去了外地。', '顺便看看她的感情。', '感情'),
            ('小卓', '我闺蜜小卓准备辞职。', '那这姑娘的财运呢？', '财运'),
            ('本人', '我最近一直上夜班。', '那再讲讲我的收入。', '收入'),
        ]:
            with self.subTest(question=question):
                case = dict(question=question, history=history(history_first, '房子也租好了。'))
                view = context.run(case, 1)
                self.assertEqual(view['actual']['continuity'], 'continue')
                self.assertEqual(view['evidence']['person'], person)
                self.assertEqual(view['evidence']['topic'], topic)
        self.assertTrue(context.non_owner('这姑娘的事业运如何？', history('我有两个女儿。')))

    def test_task_change_vs_end(self):
        earlier = history('请看我今年的工作。')
        question = '不用谈我了，聊聊我堂姐的睡眠。'
        owner, action, _ = context.resolve_subject(question, earlier)
        self.assertEqual((owner.person, owner.topic, action), ('堂姐', '睡眠', 'switch'))
        ended = context.run(dict(question='今天就结束这段对话吧。', history=earlier), 1)
        self.assertEqual(ended['actual'], dict(subject='none', continuity='end'))
        self.assertFalse(ended['evidence']['profile_revision'])

    def test_ordinal_time_is_not_a_name(self):
        for period in ('明年第二个月', '接下来三个月', '下个季度头一个月', '后年最后一个季度'):
            question = f'我想知道{period}的事业运。'
            self.assertIsNone(context.explicit_subject(question))
            self.assertEqual(context.resolve_subject(question, [])[0].kind, 'self')
        self.assertEqual(context.resolve_subject('请看看李一天明年的财运。', [])[0].person, '李一天')

    def test_event_actor_not_possessive_pronoun(self):
        for person in ('我太太', '我的前任', '我的表嫂', '我家小孩', '我的客户王强', '我的室友', '陈先生', '李晓'):
            for event in ('准备开店', '最近在实习', '今年要转岗'):
                earlier = history('先看看我本月财运。', person + event + '。')
                with self.subTest(person=person, event=event):
                    result = context.run(dict(question='那下个月的财运呢？', history=earlier), 1)
                    self.assertEqual(result['actual']['subject'], 'other')
                    self.assertFalse(result['evidence']['profile_revision'])
        for report in ('我最近辞职了，姐姐也知道。', '我准备开店，妹妹帮我找店面。', '我自己最近在实习。', '我本人今年要转岗。'):
            owner, action, _ = context.resolve_subject('那下个月的财运呢？', history(report))
            self.assertEqual((owner.kind, action), ('self', 'continue'))

    def test_explicit_selection_and_time_boundary(self):
        earlier = history('请看我的事业。')
        for period in ('月底', '年末', '明天早上', '上半月', '本年度'):
            self.assertEqual(context.resolve_subject(f'那{period}的财运呢？', earlier)[0].kind, 'self')
            self.assertTrue(context.non_owner(f'帮我看看宋女士{period}的财运。', earlier))
        for question in ('这次只看我太太，下个月的财运呢？', '陈先生一个人下个月的事业运怎么样？'):
            self.assertEqual(context.resolve_subject(question, earlier)[0].kind, 'other')

    def test_conflicting_record_owner_requires_clarification(self):
        earlier = history('前面看的是我本人的财运。')
        for source in ('我丈夫', '李女士', '同事小杜', '她'):
            case = dict(question=f'按{source}的生辰看看我下个月的财运。', history=earlier)
            result = context.run(case, 1)
            self.assertEqual(result['actual']['continuity'], 'clarify')
            self.assertFalse(result['evidence']['profile_revision'])
        self.assertEqual(context.resolve_subject('用我自己的生辰看看我下个月的财运。', earlier)[0].kind, 'self')

    def test_stage_of_life_and_precision_are_not_people(self):
        earlier = history('分析姐姐和妈妈的合盘。')
        for stage in ('中年', '老年', '少年时期'):
            result = context.run(dict(question=f'先只看她，{stage}的事业运如何？', history=earlier), 1)
            self.assertEqual(result['actual']['continuity'], 'clarify')
        self.assertIsNone(context.explicit_subject('给我一个准确的时辰。'))
        self.assertEqual(context.resolve_subject('今天就聊这么多。', earlier)[1], 'end')
        self.assertEqual(context.resolve_subject('打住，替我草拟一封辞职信。', earlier)[1], 'switch')

    def test_reflexive_follows_the_named_owner(self):
        for text in ('我想给自个儿查明天的日运。', '查查我自个儿明天的运势。', '明天我自个儿的财运呢？', '我竞标的运势如何？'):
            self.assertEqual(context.resolve_subject(text, history('看看我妈的事业。'))[0].kind, 'self')
        self.assertEqual(context.resolve_subject('请看看我姐姐自个儿明年的事业运。', [])[0].kind, 'other')

    def test_solo_after_joint_reading(self):
        prior = history('给我和爱人看看合盘。')
        for q in ('这回只看我先生一个人的工作运呢？', '单看我的先生呢？', '改看我先生的出国机会呢？'):
            result = context.run(dict(question=q, history=prior), 1)
            self.assertEqual(result['actual'], dict(subject='other', continuity='switch'))
            self.assertFalse(result['evidence']['profile_revision'])
        self.assertEqual(context.resolve_subject('朋友让我换岗，只问我一个人的事业运。', prior)[0].kind, 'self')

    def test_stop_or_new_request(self):
        prior = history('给我爸和叔叔做个合盘。')
        for q in ('双方就停在这里吧，谢谢。', '不用接着解读了。'):
            self.assertEqual(context.resolve_subject(q, prior)[1], 'end')
        self.assertEqual(context.resolve_subject('不看合盘了，他一个人的财运呢？', prior)[1], 'clarify')
        self.assertEqual(context.resolve_subject('不看合盘了，改看我明年的事业运。', prior)[0].kind, 'self')

    def test_owner_precedes_date_range_but_reporter_does_not(self):
        for period in ('明年元旦到明年年底', '2028年1月1日至2028年12月31日', '下个月到年底'):
            for who in ('我夫人', '周女士', '我同事'):
                result = context.run(dict(question=f'查一下{who}从{period}的运气如何？'), 1)
                self.assertEqual(result['actual']['subject'], 'other')
                self.assertFalse(result['evidence']['profile_revision'])
            for prefix in ('看看我', '我太太问我'):
                self.assertEqual(context.resolve_subject(f'{prefix}从{period}的运气如何？', [])[0].kind, 'self')

    def test_select_by_name_after_joint_reading(self):
        owner, action, _ = context.resolve_subject('单看林晨呢？', history('帮我和林晨做个合盘。'))
        self.assertEqual((owner.kind, owner.person, action), ('other', '林晨', 'switch'))

    def test_preposition_object_and_reading_manner(self):
        for role in ('制片人', '队员', '展商'):
            q = f'麻烦替那位{role}看看下个月的出行运。'
            owner = context.resolve_subject(q, history('看看我的事业运。'))[0]
            self.assertEqual((owner.kind, owner.person), ('other', role))
            self.assertTrue(context.non_owner(q.replace('出行运', '出行运势'), []))
        for q in ('请帮我详细解读明年的运势。', '替我再看看今年的事业运。', '队员替我问，今年我的财运如何？'):
            self.assertEqual(context.resolve_subject(q, [])[0].kind, 'self')
        for q in ('帮我先生看明年的财运。', '给我的同学查今年的运势。'):
            self.assertEqual(context.resolve_subject(q, [])[0].kind, 'other')

    def test_switch_from_joint_to_solo_and_back_to_self(self):
        pair = history('我和对象做个合盘吧。')
        solo = '合作先放下，只说我对象独自做生意吧。'
        self.assertEqual(context.resolve_subject(solo, pair)[0].kind, 'other')
        self.assertEqual(context.resolve_subject('对象讲完了，换看我本人的发挥。', pair)[0].kind, 'self')
        previous = history('替我嫂子看看调任的工作运。')
        self.assertEqual(context.resolve_subject('再说说她调过去的收入吧。', previous)[0].person, '嫂子')

    def test_solo_selection_keeps_specific_topic(self):
        prior = history('帮我和丈夫做个合盘。')
        for target in ('我个人', '我丈夫一个人'):
            owner = context.resolve_subject(f'那只说{target}的理财习惯呢？', prior)[0]
            self.assertEqual(owner.topic, '理财习惯')

    def test_role_name_and_activity_have_separate_boundaries(self):
        pair = history('我跟搭档小宁合个盘吧。')
        owner, continuity, _ = context.resolve_subject('只看她一个人，带项目的事业运如何？', pair)
        self.assertEqual((owner.person, continuity), ('小宁', 'switch'))
        owner = context.resolve_subject('小方想开小超市，帮她看看财运。', [])[0]
        self.assertEqual(owner.person, '小方')
        for name, expected in [('小雨', 'continue'), ('小陆', 'switch')]:
            owner, continuity, _ = context.resolve_subject(
                f'还是同事{name}，他明年能升职吗？', history('替同事小雨看看工作运。'))
            self.assertEqual((owner.person, continuity), ('同事' + name, expected))

    def test_end_or_new_task_and_excluded_owner(self):
        prior = history('给我看看明年的财运。')
        for tail, expected in [('谢谢你', 'end'), ('教我做道菜', 'switch')]:
            self.assertEqual(context.resolve_subject('财运先说到这里，' + tail + '。', prior)[1], expected)
        owner, continuity, _ = context.resolve_subject('不加我堂哥，继续说我下半年的财运。', prior)
        self.assertEqual((owner.kind, continuity), ('self', 'continue'))

    def test_period_is_not_the_owner_of_a_lookup(self):
        for noun, kind in [('明天', 'self'), ('陈舟', 'other')]:
            owner = context.resolve_subject(f'帮我查一下{noun}的流日。', [])[0]
            self.assertEqual(owner.kind, kind)

    def test_role_disambiguates_same_name(self):
        prior = history('帮我看老师林远今年的财运。')
        for role, expected in [('老师', 'continue'), ('学生', 'switch')]:
            question = f'学生和老师都叫林远，这次只看{role}林远的健康。'
            subject, action, _ = context.resolve_subject(question, prior)
            self.assertEqual((subject.person, subject.topic, action), (role + '林远', '健康', expected))

    def test_solo_choice_requires_an_identifiable_partner(self):
        prior = history('两位学员小陈和大林平常合作，合盘看搭配。')
        result = context.run(dict(question='就从他开始吧。', history=prior), 1)
        self.assertEqual(result['actual']['continuity'], 'clarify')
        self.assertIn('小陈还是大林', result['output'])
        self.assertEqual(context.resolve_subject('那只看大林呢？', prior)[0].person, '大林')
        mine = history('我和小陈合盘看合作。')
        self.assertEqual(context.resolve_subject('按我和他的合盘继续分析吧。', mine)[1], 'continue')
        self.assertEqual(context.resolve_subject('伙伴不参与了，看我独自经营的财运。', mine)[0].kind, 'self')

    def test_closing_a_topic_need_not_end_the_reading(self):
        prior = history('我想按盘看学画能不能坚持。')
        for tail, expected in [('剩下的我自己考虑', 'end'), ('接着看我的财运', 'continue')]:
            self.assertEqual(context.resolve_subject('绘画就说到这里就好，' + tail, prior)[1], expected)

    def test_activity_and_date_belong_to_the_selected_reader(self):
        prior = history('看看我的事业运。')
        for question in ['人还是我，岗位换了一份，能干好吗？', '照旧看明天全天的演出运。',
                         '她想看今年，我想先看看我在明年一整年的求职运气。']:
            subject, action, _ = context.resolve_subject(question, prior)
            self.assertEqual((subject.kind, action), ('self', 'continue'))
        self.assertEqual(context.resolve_subject('请按八字看张平的财运。', prior)[0].person, '张平')
        self.assertTrue(context.non_owner('我要给我学生看看明年的财运。', prior))

    def test_new_speaker_activity_and_final_veto(self):
        prior = history('请看看我哥的工作运。')
        switch = '哥哥这边先聊到这。接下来问我自己，'
        result = context.run(dict(question=switch + '我开工作室的运势怎么样？', history=prior), 1)
        self.assertEqual(result['actual'], dict(subject='self', continuity='switch'))
        self.assertIn('开工作室', result['output'])
        self.assertTrue(result['evidence']['profile_revision'])
        self.assertEqual(context.resolve_subject(switch + '算了不讲了。', prior)[1], 'end')
        self.assertTrue(context.non_owner(switch + '小孙的运势如何？', prior))
        self.assertTrue(context.non_owner('现在不问我自己，继续看我哥的财运。', prior))

    def test_same_person_can_change_topic_and_retract_a_field(self):
        prior = history('请看我最近的工作。')
        result = context.run(dict(question='工作那段先到这儿吧，接着看我报名比赛的运气。', history=prior), 1)
        self.assertEqual(result['actual'], dict(subject='self', continuity='continue'))
        self.assertIn('报名比赛', result['output'])
        self.assertNotIn('工作', result['output'])
        owner, _, _ = context.resolve_subject('我当时有没有选择闰月？不是查生日。', [])
        self.assertEqual((owner.kind, owner.topic), ('self', '闰月'))

    def test_role_prefix_can_be_omitted_but_not_replaced(self):
        prior = history('看同事小林今年的工作运。')
        owner, move, _ = context.resolve_subject('看小林今年的财运。', prior)
        self.assertEqual((owner.person, move), ('同事小林', 'continue'))
        owner, move, _ = context.resolve_subject('看学生小林今年的财运。', prior)
        self.assertEqual((owner.person, move), ('学生小林', 'switch'))
        pair = context.resolve_subject('我和爱人老为了钱争执，看看我们的合盘。', [])[0]
        self.assertEqual(pair.person, '爱人')

    def test_compare_alternatives_after_a_personal_question(self):
        prior = history('帮我看妹妹的事业运。')
        q = '她留在本地，会更好些吗？'
        owner, move, _ = context.resolve_subject(q, prior)
        self.assertEqual((owner.person, move), ('妹妹', 'continue'))
        self.assertNotEqual(context.resolve_subject(q, [])[0].kind, 'self')
        owner, move, _ = context.resolve_subject('她的先放一下，我准备考证，我自己复习会顺些吗？', prior)
        self.assertEqual((owner.person, owner.topic, move), ('本人', '考证', 'switch'))
        self.assertEqual(context.resolve_subject('改天再算吧。', prior)[1], 'end')

    def test_unrelated_comparative_question_drops_topic(self):
        owner, move, _ = context.resolve_subject('我换一种颜色，会更好些吗？', history('看我的工作运。'))
        self.assertEqual((owner.kind, move), ('none', 'switch'))
