"""Offline checks for the shared subject decision and the visible replay."""
import unittest

import learning_context as context


def history(*questions):
    return [line for q in questions for line in (q, '好。')]


class SubjectTests(unittest.TestCase):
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
