"""Synthetic text only. No account, server, device, clock or model."""
import unittest
from copy import deepcopy

from impression_questions import BANK, choose, declines_followup, feedback, known


def turn(text, thread='a', day='2026-12-23', **extra):
    return dict(id='user-id', thread=thread, reply_id='reply-id', text=text, day=day,
                mode='renli', **extra)


def answer(key, value, day='2026-12-23'):
    item = BANK[key]
    return dict(item, day=day, answer=item['choices'][value] if isinstance(value, int) else value)


OPENING = {'company', 'followup'}


class Questions(unittest.TestCase):
    def test_request_ending_in_a_courtesy_question_is_still_a_request(self):
        custom = answer('company', '先听我讲完，下次见面等我自己提，好吗？')
        self.assertEqual(known([], [custom]), OPENING)
        self.assertNotIn(choose([], [custom], {'company'})['id'], OPENING)
        for text in ('我累时你先听我讲完，好不好？', '我累的时候请你先听我说完好吗？'):
            with self.subTest(text=text):
                self.assertEqual(known([turn(text)], []), {'company'})
                self.assertEqual(choose([turn(text)], [], set())['id'], 'followup')
        for text in ('我是不是该让你先听我说完，好吗？', '你觉得下次等我自己提，好不好？',
                     '我在考虑下次等我自己提，好吗？', '我该先听我讲完还是等我自己提，好吗？',
                     '我累的时候你会先听我讲完吗？', '我想问，等我自己提，好不好？'):
            with self.subTest(text=text):
                self.assertFalse(known([turn(text)], []))
                self.assertEqual(known([], [answer('company', text)]), {'company'})
                self.assertFalse(declines_followup([turn(text)]))

    def test_concrete_scene_then_followup_then_company_even_if_first_was_skipped(self):
        for text, key in (
            ('把画到一半的那幅画拿出来。', 'painting'),
            ('我想接着画那张没画完的画。', 'painting'),
            ('约朋友好好吃顿饭，好久没见了。', 'reunion'),
            ('我想跟很久没见的朋友一起吃饭。', 'reunion'),
            ('我终于把拖了好久的项目搞定了，太开心了！', 'win'),
            ('我刚做成一件很难的事，真开心！', 'win'),
            ('刚做成一件很难的事，真开心！', 'win'),
            ('我做成了一件开心的事。', 'win'),
        ):
            with self.subTest(text=text):
                h = [turn('想去河边坐一会儿。'), turn(text)]
                self.assertEqual(choose(h, [], set())['id'], key)
                self.assertEqual(choose(h, [], {key})['id'], 'followup')
                self.assertEqual(choose(h, [answer(key, 1)], {key})['id'], 'followup')
                answers = [answer('followup', 1), answer(key, 1)]
                self.assertEqual(choose(h, answers, {key, 'followup'})['id'], 'company')
                self.assertNotIn(choose(h, answers, OPENING | {key})['id'], OPENING | {key})

    def test_scene_does_not_override_known_preference_or_answer(self):
        h = [turn('不用主动问我。'), turn('我想接着画那张没画完的画。')]
        self.assertEqual(choose(h, [], set())['id'], 'painting')
        self.assertNotEqual(choose(h, [answer('painting', 0)], {'painting'})['id'], 'followup')
        h = [turn('我想把画到一半的那幅画拿出来，先看看画到哪儿了。')]
        self.assertIn('painting', known(h, []))
        self.assertEqual(choose(h, [], set())['id'], 'company')
        h = [turn('我希望你先听我说完。'), turn('约朋友好好吃顿饭。')]
        self.assertEqual(choose(h, [], set())['id'], 'reunion')
        self.assertEqual(choose(h, [], {'reunion'})['id'], 'followup')
        self.assertNotIn(choose(h, [], {'reunion', 'followup'})['id'], OPENING)

    def test_no_invented_first_day_scene(self):
        for h in ([], [turn('今天好累。')], [turn('我今天加班了。'), turn('想去河边坐坐。就想自己待会儿。')],
                  [turn('我终于下班了，想去河边坐坐。')], [turn('我喜欢画画。')], [turn('我喜欢跟朋友聊天。')],
                  [turn('我今天挺开心的。')], [turn('我今天好累，想约朋友吃顿饭。')],
                  [turn('我还没做成这件很难的事。')], [turn('我想约朋友吃饭吗？')],
                  [turn('我想接着画那幅没画完的画。'), turn('我刚下班，好累。')],
                  [turn('如果我做成了这件很难的事。')], [turn('我想让女儿把没画完的画拿出来。')],
                  [turn('接下来每一句都翻成英文。'), turn('把画到一半的那幅画拿出来。')]):
            with self.subTest(history=h):
                self.assertEqual(choose(h, [], set())['id'], 'company')
                self.assertEqual(choose(h, [answer('company', 0)], {'company'})['id'], 'followup')

    def test_only_an_explicit_refusal_blocks_a_greeting(self):
        for text in ('以后别再问我上次的事，等我自己提', '不用主动问我', '上次的事不用再问我了。', '下次不用问我了。',
                     '我希望你别主动问我。', '下次见面别再问我上次的事。', '等我自己提，好吗？',
                     '我想说的时候会自己提，不用你问。',
                     '别再主动提起上次那件事。', '我不想让你主动问我。', '下次别再问我这件事了。'):
            with self.subTest(text=text):
                h = [turn(text), turn('今天风好大。')]
                self.assertIs(declines_followup(h), True)
                self.assertIn('followup', known(h, []))
        for text in ('见面时，轻轻问我一句。', '我想留个续聊的入口。', '别给我建议。',
                     '别问我上次考试的分数。', '不用主动问我朋友。', '等我自己提建议。',
                     '我不是让你别主动问我。', '我没有说过不用主动问我。', '你可以等我自己提吗？',
                     '我朋友说，以后别再问我上次的事，等我自己提。', '他希望不用主动问我。',
                     '你刚才说，等我自己提。', '如果我说不用主动问我，你会怎么做？',
                     '帮我翻译一句，不用主动问我。', '“不用主动问我”这句话太生硬了。'):
            with self.subTest(text=text):
                self.assertIs(declines_followup([turn(text)]), False)
        self.assertFalse(declines_followup([turn('不用主动问我。', role='assistant')]))
        self.assertFalse(declines_followup([]))

    def test_decline_in_subtitles_only_counts_after_exit_or_on_another_thread(self):
        h = [turn('接下来每句都翻成英文。'), turn('不用主动问我。')]
        self.assertFalse(declines_followup(h))
        self.assertTrue(declines_followup(h + [turn('不用主动问我。', thread='b')]))
        self.assertTrue(declines_followup(h + [turn('不用翻译了。'), turn('不用主动问我。')]))

    def test_first_visit_and_greeting_contract(self):
        first = choose([turn('今天好累。')], [], set())
        self.assertEqual(first['id'], 'company')
        self.assertEqual(first['choices'], ['先听我讲完', '帮我一起想个办法', '聊点别的，让我缓缓'])
        for i in range(3):
            second = choose([], [answer('company', i)], set())
            self.assertEqual(second['id'], 'followup')
            self.assertEqual(second['choices'], ['等我自己提', '给我留个续聊的入口', '见面时，轻轻问我一句'])

    def test_a_scene_alone_does_not_answer_the_question(self):
        history = [turn('今天好累，刚加完班。'), turn('我想明天准时下班。')]
        self.assertFalse(known(history, []))
        self.assertEqual(choose(history, [], OPENING)['id'], 'overtime')
        history.append(turn('我会让同事明早再找我。'))
        self.assertIn('overtime', known(history, []))
        self.assertNotEqual(choose(history, [], OPENING)['id'], 'overtime')

    def test_can_start_with_just_the_second_question_or_neither(self):
        history = [turn('我累的时候只想让你先听我把话说完，不用给我建议。')]
        self.assertEqual(choose(history, [], set())['id'], 'followup')
        history.append(turn('以后上次没聊完的事，你别主动问我。'))
        self.assertEqual(known(history, []), OPENING)
        self.assertNotIn(choose(history, [], set())['id'], OPENING)

    def test_opening_paraphrases(self):
        for key, phrases in {
            'company': ('你先听着就行。', '别急着给我建议。', '我说「好累」的时候就陪着我。',
                        '我只想吐槽。', '帮我一起想个办法吧', '我心情不好就想换个话题。'),
            'followup': ('等我自己说吧。', '我自己会提起的。', '下次见面，轻轻问我一句。',
                         '你别再问我上次的事。', '下次给我留个入口就好。', '不用追着我问。'),
        }.items():
            for text in phrases:
                with self.subTest(text=text):
                    self.assertEqual(known([turn(text)], []), {key})

    def test_custom_answer_covers_multiple_questions_and_can_change(self):
        old = answer('company', '先听我说。下次等我自己提。回家我就想一个人安静待着。')
        self.assertEqual(known([], [old]), OPENING | {'home'})
        self.assertNotIn(choose([], [old], {'company'})['id'], OPENING | {'home'})
        self.assertEqual(choose([], [answer('company', '我想听点音乐。')], set())['id'], 'followup')
        self.assertEqual(choose([], [], OPENING)['id'], 'home')  # source removed, issued IDs stay excluded

    def test_custom_answer_can_be_another_choice_or_mention_a_new_scene(self):
        for key, item in BANK.items():
            source = 'home' if key == 'company' else 'company'
            for value in item['choices']:
                self.assertIn(key, known([], [answer(source, value)]), (source, value))
        custom = answer('company', '先聊点别的吧。我最近又开始画画了。')
        self.assertEqual(choose([], [custom], OPENING)['id'], 'painting')

    def test_more_than_one_way_to_spend_the_extra_hour(self):
        yesterday = [answer('followup', 0), answer('company', 1)]
        for text, key in (
            ('快下班时，同事让我看一眼方案。这一眼，一直看到七点半。', 'overtime'),
            ('想去河边坐坐。其实去哪儿都行，就想自己待会儿。', 'quiet'),
            ('约朋友好好吃顿饭，好久没见了。', 'reunion'),
            ('把画到一半的那幅画拿出来。', 'painting'),
        ):
            with self.subTest(text=text):
                self.assertEqual(choose([turn(text)], yesterday, OPENING)['id'], key)

    def test_selected_answer_and_new_chat_each_change_the_next_question(self):
        for i, key in enumerate(('win', 'help', 'detour')):
            yesterday = [answer('followup', 2), answer('company', i)]
            self.assertEqual(choose([], yesterday, OPENING)['id'], key)
            recent = [turn('我在学画画。'), turn('我这周又在单曲循环。今天我终于升职了！', day='2026-12-24')]
            self.assertEqual(choose(recent, yesterday, OPENING)['id'], 'win')
        self.assertEqual(choose([], [answer('home', 1)], OPENING)['id'], 'cooking')
        self.assertEqual(choose([], [answer('home', 2)], OPENING)['id'], 'quiet')

    def test_prior_evidence_is_not_limited_to_recent_messages(self):
        history = [turn('以后我想聊的时候会自己提起。'), turn('我想先听你说结论。')]
        history += [turn('今天的日运怎么样？') for _ in range(100)]
        history += [turn('我希望你先听我说完。')]
        self.assertTrue(OPENING <= known(history, []))

    def test_reported_translated_and_hypothetical_speech_is_not_mine(self):
        for text in (
            '你觉得我累了应该让你先听我讲完吗？', '我会不会更希望你别主动问我',
            '假如我说累了，先听我讲完。', '如果我喜欢画画，那就听我说。',
            '帮我翻译：先听我讲完，等我自己提。', '请把“我喜欢画画”翻成英文。',
            '我朋友只想让你先听我讲完。', '她说，先听我讲完，下次等我自己提。',
            '我妈希望我别给建议。', '帮我改写这句，先听我说，别主动问。',
            '你刚才说，先听我说，等我自己提。', '助手回复：等我自己提。',
            '「先听我讲完，等我自己提」这句话像人说的吗？', '我替朋友问，别给建议。',
            '我同事最近一直在画画。', '假设我下班后喜欢画画。',
            '我喜欢的那个人喜欢独处。', '我希望他能按时下班。', '我想让女儿学画画。',
            '我想给妹妹买一套画笔。', '我想学画画，别再问我这件事。',
            '我说过了，别记这句，我喜欢独处。', '她下班之后喜欢听歌。',
            '小陈跟我说，等我自己提。', '我想知道你会不会主动问我。',
        ):
            with self.subTest(text=text):
                self.assertEqual(known([turn(text)], []), set())
                self.assertEqual(choose([turn(text)], [], OPENING)['id'], 'home')
                self.assertEqual(known([], [answer('home', text)]), {'home'})

    def test_assistant_and_out_of_scope_fields_do_not_contribute(self):
        h = [turn('下次等我自己提。', role='assistant'),
             turn('我的日柱是什么？', reply='先听我讲完。', content='最近想画画。')]
        self.assertEqual(known(h, []), set())
        self.assertEqual(choose(h, [], OPENING)['id'], 'home')

    def test_no_new_question_on_an_explicitly_declined_activity(self):
        h = [turn('我想学画画。')]
        self.assertEqual(choose(h, [], OPENING)['id'], 'painting')
        h.append(turn('我不喜欢画画了。'))
        self.assertNotEqual(choose(h, [], OPENING)['id'], 'painting')

    def test_picking_a_topic_is_not_the_same_as_answering_how_to_offer_support(self):
        h = [turn('请帮我分析一下这份方案。'), turn('我打算下次约朋友聊聊天。')]
        self.assertFalse(OPENING & known(h, []))
        self.assertEqual(choose(h, [], OPENING)['id'], 'reunion')

    def test_standing_translation_is_thread_local_and_ends(self):
        h = [turn('接下来我发的每一句都翻成英文，只给译文。')]
        h += [turn('我喜欢画画。') for _ in range(12)]
        h += [turn('先听我讲完。'), turn('没聊完就等我自己提。', thread='b')]
        self.assertEqual(known(h, []), {'followup'})
        self.assertEqual(choose(h, [], OPENING)['id'], 'home')
        h += [turn('不用翻译了。'), turn('我希望你先听我讲完。')]
        self.assertEqual(known(h, []), OPENING)
        self.assertEqual(known([turn('翻译：先听我讲完。'), turn('先听我说。')], []), {'company'})

    def test_known_scene_details_do_not_trigger_the_same_question_again(self):
        for text, key in (
            ('我回家想看到一盏小灯。', 'home'),
            ('我想去河边坐坐。', 'walk'),
            ('我独处的时候会把手机静音。', 'quiet'),
            ('我喜欢把好听的歌单曲循环。', 'song'),
            ('我通常看完电影就走了。', 'film'),
            ('我想和朋友聊聊以前的事。', 'reunion'),
            ('我周末想睡到自然醒。', 'weekend'),
            ('我早上醒来喜欢先赖床。', 'morning'),
            ('我在外地旅行第一站总是菜市场。', 'travel'),
        ):
            with self.subTest(text=text):
                self.assertIn(key, known([turn(text)], []))
                self.assertIn(key, known([], [answer('company', text)]))
                self.assertNotEqual(choose([turn(text)], [], OPENING)['id'], key)

    def test_every_scene_has_three_concrete_replies_and_a_neutral_escape(self):
        self.assertEqual(len({q['text'] for q in BANK.values()}), len(BANK))
        for key, item in BANK.items():
            with self.subTest(key=key):
                self.assertEqual(set(item), {'id', 'text', 'choices'})
                self.assertEqual(item['id'], key)
                self.assertEqual(len(item['choices']), 3)
                self.assertEqual(len(set(item['choices'])), 3)
                other = feedback(key, '我自己写的细节，别复述。')
                self.assertNotIn('我自己写的细节', other)
                self.assertNotIn('下次', other)
                replies = {feedback(key, choice) for choice in item['choices']}
                self.assertEqual(len(replies), 3)
                self.assertNotIn(other, replies)
                self.assertTrue(all(replies))

    def test_stable_fresh_copy_and_no_padding_when_exhausted(self):
        history, answers, skipped = [turn('我喜欢画画。')], [answer('company', 1)], {'followup'}
        before = deepcopy((history, answers, skipped, BANK))
        first = choose(history, answers, skipped)
        first['choices'].pop()
        self.assertEqual((history, answers, skipped, BANK), before)
        seen = set()
        for _ in range(len(BANK) + 1):
            current = choose([], [], seen)
            if current is None:
                break
            self.assertNotIn(current['id'], seen)
            seen.add(current['id'])
        self.assertGreaterEqual(len(seen), 20)
        self.assertIsNone(choose([], [], seen))
        self.assertIsNone(choose(history, answers, set(BANK)))


if __name__ == '__main__':
    unittest.main()
