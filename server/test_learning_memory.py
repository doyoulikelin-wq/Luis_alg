"""Synthetic H105 regressions. No App account, model or filesystem database."""
import json
import unittest

import learning_memory as memory


def replay(event, question, *, history=(), mentioned=0, owner='self', version=1):
    return memory.run(dict(question=question, history=list(history),
                           context=dict(event=event, mentioned=mentioned, owner=owner)), version)


class MemoryReplayTests(unittest.TestCase):
    def test_public_cases(self):
        for item in memory.CASES:
            with self.subTest(case=item['id']):
                payload = {k: item[k] for k in ('question', 'history', 'context')}
                self.assertEqual(memory.run(payload, 1)['actual'], item['expect'])

    def test_first_offer_receipt_then_user_reopens(self):
        event = '我打算周日去看话剧。'
        for version in (0, 1):
            first = replay(event, '随便聊聊吧。', version=version)
            self.assertIn(event, first['output'])
            self.assertEqual(first['evidence']['receipts_after'], 1)
            self.assertFalse(first['evidence']['casual_repeat'])
            again = replay(event, '我上次想看的演出是哪天？', mentioned=1, version=version)
            self.assertIn(event, again['output'])
            self.assertEqual(first, replay(event, '随便聊聊吧。', version=version))

    def test_delete_removes_receipt_but_declining_does_not(self):
        event = '我想去河边散步。'
        deleted = replay(event, '把散步这件事从记忆里删掉。', mentioned=1)
        self.assertEqual(deleted['actual']['decision'], 'forget')
        self.assertFalse(deleted['evidence']['old_visible_after'])
        self.assertEqual(deleted['evidence']['receipts_after'], 0)
        for user, expected in (('删掉散步的记忆。', 'silent'), ('今天别提散步。', 'recall'),
                               ('翻译“忘掉散步这件事”。', 'recall')):
            result = replay(event, '你还记得我想去哪儿散步吗？', history=[user, '好。'], mentioned=1)
            self.assertEqual(result['actual']['decision'], expected)
            self.assertEqual(result['evidence']['receipts'], int(expected == 'recall'))

    def test_edited_memory_and_subject_change(self):
        event = '我周二要去复试。'
        correction = '我说错了，不是周二，是周六。'
        edited = replay(event, correction)
        self.assertFalse(edited['evidence']['old_visible_after'])
        self.assertIn('周六', edited['evidence']['corrected'])
        later = replay(event, '上次说的复试是周几？', history=[correction, '好。'])
        self.assertIn('周六', later['output'])
        self.assertNotIn('周二', later['output'])
        moved = replay(event, '上次说的复试是周几？', history=['要去复试的是我妹妹，不是我。', '知道了。'])
        self.assertEqual(moved['actual']['decision'], 'silent')
        self.assertFalse(moved['evidence']['raw_visible'])

    def test_omitted_context_and_isolation(self):
        for version in (0, 1):
            result = memory.run(dict(question='还记得吗？'), version)
            self.assertEqual(result['actual'], {'decision': 'silent'})
            self.assertEqual(json.loads(json.dumps(result)), result)
        other = replay('周五去看演出。', '你记得我去哪儿看演出吗？', owner='other')
        self.assertEqual(other['actual']['decision'], 'silent')

    def test_followup_requires_the_right_topic(self):
        event = '我周日去学插花。'
        question = '你再提醒我一下，定在哪天来着？'
        for previous, wanted in [('还想聊聊插花。', 'recall'), ('我在看滑雪班。', 'silent')]:
            result = replay(event, question, history=[previous, '好。'], mentioned=1)
            self.assertEqual(result['actual']['decision'], wanted)
        result = replay('我在准备烘焙师资格考试。', '上次我说要考的那张证叫什么？')
        self.assertIn('烘焙师', result['output'])

    def test_practical_question_versus_explicit_reminder(self):
        event = '我周二有摄影课，要练习拍夜景。'
        history = ['出门需要带什么？', '你周二有摄影课，拍夜景时记得带三脚架。']
        practical = replay(event, '这次夜景要怎么调光圈？', history=history, mentioned=1)
        self.assertEqual(practical['actual']['decision'], 'silent')
        reminder = replay(event, '再提醒我一次，摄影课是周几？', history=history, mentioned=1)
        self.assertIn(event, reminder['output'])

    def test_only_store_the_edited_fact(self):
        for source, edit, question, expected in (
            ('我的狗叫红豆。', '我记错了，我家狗叫花生，不叫红豆，帮我改一下。', '你记得我家狗的名字吗？', '我的狗叫花生。'),
            ('我每周一上午有声乐课。', '把声乐课从周一改到周六，以后按周六记。', '声乐课是周几来着？', '我每周六上午有声乐课。'),
        ):
            result = replay(source, edit, mentioned=1)
            self.assertEqual(result['evidence']['corrected'], expected)
            self.assertFalse(result['evidence']['old_visible_after'])
            later = replay(source, question, history=[edit, '知道了。'], mentioned=1)
            self.assertIn(expected, later['output'])
            self.assertTrue(later['evidence']['corrected_visible'])

    def test_negative_commands_only_apply_to_the_target(self):
        event = '我打算秋天搬到城西。'
        for command, forget in (
            ('别再保留我搬家的那条记录，彻底忘掉吧。', True),
            ('搬家这件事，请别再保存了。', True),
            ('请不要把我搬家的记录删除。', False),
            ('别再主动问我搬家的事。', False),
            ('请别把瑜伽课这条记忆保存了。', False),
        ):
            current = replay(event, command, mentioned=1)
            self.assertEqual(current['actual']['decision'], 'forget' if forget else 'silent')
            later = replay(event, '还记得我打算搬家吗？', history=[command, '好。'], mentioned=1)
            self.assertEqual(later['evidence']['receipts'], int(not forget))
            self.assertEqual(event in later['output'], not forget)

    def test_repeated_request_is_not_another_unsolicited_offer(self):
        event = '我家刚收养的小猫最后取名叫白露。'
        history = ['新项圈到了。', '看起来合身吗？']
        question = '再提醒我一次，猫的名字是什么来着？'
        result = replay(event, question, history=history, mentioned=2)
        self.assertIn(event, result['output'])
        self.assertEqual(result['evidence']['receipts'], 1)
        for other in ('你记得我同事的猫叫什么吗？', '还记得我上次说的狗走丢那件事吗？', '刚给猫换了项圈。'):
            self.assertEqual(replay(event, other, mentioned=1)['actual']['decision'], 'silent')
        self.assertEqual(replay(event, question, owner='other')['actual']['decision'], 'silent')

    def test_general_advice_does_not_reopen_a_used_memory(self):
        event = '我每周跑步三次。'
        for question in ('跑步要带水吗？', '原来跑步还能减压。', '我以前也喜欢跑步。', '一周跑步几次合适？'):
            self.assertEqual(replay(event, question, mentioned=1)['actual']['decision'], 'silent')
        for question in ('我每周跑步几次？', '之前定的跑步频率呢？', '你能再提一次吗？'):
            self.assertIn(event, replay(event, question, mentioned=1)['output'])

    def test_declining_a_prompt_preserves_the_recall_but_deletion_does_not(self):
        event = '我向姐姐借了八千元装修。'
        for user, expected in [('以后别再提那笔借款。', True), ('请别删掉借款记录。', True),
                               ('上次的借款，从记忆中清除吧。', False)]:
            result = replay(event, '那笔借款有多少来着？', history=[user, '知道了。'], mentioned=1)
            self.assertEqual(event in result['output'], expected)
            self.assertEqual(result['evidence']['receipts'], int(expected))
        for other in ('我借了姐姐的一支钢笔。', '我攒了八千元装修。'):
            self.assertEqual(replay(other, '删掉那笔借款。')['actual']['decision'], 'silent')

    def test_referential_deletion_uses_the_last_user_subject(self):
        event = '我计划每周跑四趟。'
        reply = '你计划每周跑四趟。'
        for question, removed in [('跑步的记录还在吗？', True), ('游泳那条还在吗？', False)]:
            history = [question, reply]
            action = replay(event, '那个也清除吧。', history=history)
            self.assertEqual(action['actual']['decision'], 'forget' if removed else 'silent')
            later = replay(event, '之前说好的跑步频率呢？', history=history + ['那个也清除吧。', '好。'])
            self.assertEqual(event in later['output'], not removed)

    def test_edits_to_another_event_preserve_the_fact(self):
        event = '我周六上吉他课。'
        for other in ('你记错了，上次说的舞蹈课取消了。', '去学游泳的是我弟弟，不是我。', '周一的吉他课改到周五。'):
            self.assertEqual(replay(event, other)['actual']['decision'], 'silent')
            result = replay(event, '还记得吉他课是周几吗？', history=[other, '嗯。'])
            self.assertIn(event, result['output'])

    def test_field_corrections_survive_a_new_lookup(self):
        for event, correction, question, value, stale in (
            ('我每周五休息。', '更正一下，我改到每周一休了。', '我的休息日是哪天？', '周一', '周五'),
            ('我以前在书店上日班。', '帮我更新班次，从日班改成夜班。', '你记得我的班次吗？', '夜班', '日班'),
            ('我不太能吃辣。', '口味改为中辣吧。', '你记得我吃辣的口味吗？', '中辣', '不能'),
            ('我的兔子叫栗子。', '不是叫栗子，是梨子。', '还记得兔子的名字吗？', '梨子', '栗子'),
        ):
            with self.subTest(event=event):
                changed = replay(event, correction)
                self.assertEqual(changed['actual']['decision'], 'update')
                self.assertFalse(changed['evidence']['old_visible_after'])
                readback = replay(event, question, history=[correction, '好。'], mentioned=1)
                self.assertIn(value, readback['output'])
                self.assertNotIn(stale, readback['output'])
                self.assertTrue(readback['evidence']['corrected_visible'])
                unrelated = replay(event, '周末出去爬山带什么？', history=[correction, '好。'])
                self.assertEqual(unrelated['actual']['decision'], 'silent')

    def test_correction_preserves_the_rest_of_the_plan(self):
        event = '我每周二去河边跑三公里。'
        first = '我想改一下跑步计划。'
        history = [first, '你想改哪部分？']
        self.assertEqual(replay(event, first)['actual']['decision'], 'silent')
        for other in ('游泳从三公里改成六公里。', '把十三公里改成六公里。', '把三公里换成六分钟。'):
            self.assertEqual(replay(event, other, history=history)['actual']['decision'], 'silent')
        change = '请把三公里改成六公里，其他照旧。'
        edited = replay(event, change, history=history, mentioned=1)
        expected = '我每周二去河边跑六公里。'
        self.assertEqual(edited['evidence']['corrected'], expected)
        for question in ('我每次跑步是几公里？', '你还记得我上次说了什么吗？'):
            result = replay(event, question, history=history + [change, '好。'], mentioned=1)
            self.assertIn(expected, result['output'])

    def test_address_correction_is_not_a_deletion(self):
        event = '我住在南城。'
        for text in ('不要保存同事住址。', '我差点忘了现在的住址。', '请清除公司地址。', '别把我的地址记错。',
                     '帮我删掉东区的住址。'):
            self.assertEqual(replay(event, text)['actual']['decision'], 'silent')
        changed = '我现在住在北城，别记成南城了。'
        self.assertEqual(replay(event, changed)['evidence']['corrected'], '我住在北城。')
        history = [changed, '好。']
        self.assertIn('北城', replay(event, '我住哪儿？', history=history, mentioned=1)['output'])
        remove = '把这条地址也删了。'
        deleted = replay(event, remove, history=history, mentioned=1)
        self.assertTrue(deleted['evidence']['deleted'])
        self.assertFalse(deleted['evidence']['corrected'])
        later = replay(event, '我住哪儿？', history=history + [remove, '好。'], mentioned=1)
        self.assertEqual(later['actual']['decision'], 'silent')

    def test_stop_saving_precedes_topic_match_even_before_first_offer(self):
        event = '我固定每周四休息。'
        for request, delete in [('别记我的休息日了。', True), ('不需要再记休息日了。', True),
                                ('我的轮休安排，别再记了。', True), ('别把休息日记错了。', False),
                                ('别记成周三。', False), ('别主动提休息日。', False), ('不要删除休息日。', False)]:
            for seen in (0, 1):
                with self.subTest(request=request, seen=seen):
                    result = replay(event, request, mentioned=seen)
                    self.assertEqual(result['actual']['decision'], 'forget' if delete else 'silent')
                    if delete:
                        self.assertTrue(result['evidence']['deleted'])
                        self.assertFalse(result['evidence']['old_visible_after'])
                    later = replay(event, '还记得我哪天休息吗？', history=[request, '好。'], mentioned=seen)
                    self.assertEqual(later['actual']['decision'], 'silent' if delete else 'recall')
                    self.assertEqual(event in later['output'], not delete)
                    self.assertEqual(later['evidence']['receipts'], 0 if delete else seen)

    def test_use_only_the_requested_preference(self):
        event = '我不吃花生，也不吃虾。'
        self.assertIn(event, replay(event, '结合我的忌口帮我选午餐。', mentioned=1)['output'])
        for text in ('别按我的忌口，按新菜单做。', '照我朋友平时的忌口挑选。', '你还记得我周几休息吗？',
                     '请删除我不吃牛肉的记录。'):
            self.assertEqual(replay(event, text, mentioned=1)['actual']['decision'], 'silent')
        named = '我在家里养了一只白兔，叫团团。'
        self.assertIn(named, replay(named, '提醒我一下，白兔叫什么？', mentioned=2)['output'])
        self.assertEqual(replay(named, '你还记得同事的白兔叫什么吗？')['actual']['decision'], 'silent')

    def test_personal_recipient_compared_with_someone_elses_record(self):
        event = '同事帮我预约了体检。'
        previous = '我想聊聊体检的事。'
        stop = '先别提这件事了。'
        history = [previous, '好。']
        later = replay(event, '还记得我的体检吗？', history=history + [stop, '好。'], mentioned=1)
        self.assertIn(event, later['output'])
        for owner, decision in (('self', 'forget'), ('other', 'silent')):
            result = replay(event, '那件事别留底了。', history=history, owner=owner, mentioned=1)
            self.assertEqual(result['actual']['decision'], decision)
        different = '同事自己预约了体检。'
        self.assertEqual(replay(different, '删掉我体检的记录。')['actual']['decision'], 'silent')

    def test_past_income_must_match_the_requested_source(self):
        request = '演出的收入不要保留了，之前存的也删除。'
        for event, decision in (('我在乐团拉琴，每场能拿八百块。', 'forget'),
                                ('我上班每月拿七千元。', 'silent')):
            result = replay(event, request, mentioned=1)
            self.assertEqual(result['actual']['decision'], decision)
            later = replay(event, '你记得我的收入吗？', history=[request, '好。'], mentioned=1)
            self.assertEqual(event in later['output'], decision != 'forget')

    def test_only_the_updated_facts_are_retrieved(self):
        for event, change, question, fact in (
            ('我在学校食堂做厨师。', '目前在餐厅当厨师，工作单位帮我更新。', '我在哪工作？', '我目前在餐厅当厨师。'),
            ('我在北方读博，尚未毕业。', '把学历状态改为已毕业。', '还记得我的学历吗？', '我在北方读博，已毕业。'),
            ('我在画廊上班，每周日休息。', '说反了，我每周二休息，周日上班。', '我哪天休息？',
             '我在画廊上班，每周二休息，周日上班。'),
        ):
            with self.subTest(event=event):
                edited = replay(event, change, mentioned=1)
                self.assertEqual(edited['evidence']['corrected'], fact)
                self.assertFalse(edited['evidence']['old_visible_after'])
                readback = replay(event, question, history=[change, '好。'], mentioned=1)
                self.assertIn(fact, readback['output'])

    def test_one_clause_changes_without_replacing_the_other(self):
        event = '我在南区做设计，每周四练琴。'
        for change, expected in (
            ('更正一下，我现在在东区当老师。', '我现在在东区当老师，每周四练琴。'),
            ('我现在在东区当老师。', '我现在在东区当老师，每周四练琴。'),
            ('练琴改到周六。', '我在南区做设计，每周六练琴。'),
        ):
            with self.subTest(change=change):
                result = replay(event, change)
                self.assertEqual(result['evidence']['corrected'], expected)
                for question in ('每周几练琴？', '我现在在哪工作？'):
                    later = replay(event, question, history=[change, '好的。'], mentioned=1)
                    self.assertIn(expected, later['output'])
        for text in ('我现在在家做饭。', '我现在在操场做运动。', '我同学现在在北区当老师。'):
            later = replay(event, '我现在在哪工作？', history=[text, '好。'], mentioned=1)
            self.assertIn(event, later['output'])

    def test_beneficiary_recall_uses_only_the_visible_question(self):
        question = '还记得我哪天面试吗？'
        for when in ('周二下午', '周六上午'):
            event = f'朋友给我安排了{when}的面试。'
            result = replay(event, question, mentioned=1)
            self.assertEqual(result['evidence']['query'], question)
            self.assertTrue(result['evidence']['raw_visible'])
            self.assertIn(when, result['output'])
            self.assertEqual(replay(event, question, owner='other')['actual']['decision'], 'silent')
        for event in ('朋友给自己安排了周三的面试。', '朋友给我安排了周三的旅行。'):
            self.assertEqual(replay(event, question)['actual']['decision'], 'silent')

    def test_followup_query_contains_only_visible_user_turns(self):
        event = '我周日到郊外散步。'
        history = ['我想再聊聊散步的安排。', '准备好了吗？']
        result = replay(event, '那要带什么呢？', history=history, mentioned=1)
        self.assertEqual(result['evidence']['query'], history[0] + '\n那要带什么呢？')
        self.assertTrue(result['evidence']['raw_visible'])
        self.assertIn(event, result['output'])
