"""Synthetic App exchanges. Only the reading executor is replaced."""
import unittest

import test_gx63_11 as fixture


ASK = '看一下我的大运'
LUCK = {'focus': ['luck'], 'verified': ['luck']}
TURNS = (
    ('甲戌大运这个词怎么理解，怎么推出来的', 'tianji'),
    ('甲戌之前是什么', 'tianji'),
    ('甲戌是流盘吗', 'tianji'),
    ('能帮我把出生到九十岁的每步大运按年份列出来吗', 'tianji'),
    ('我是00年生的', 'renli'),
    ('应该由谁核对，我的生辰不是已经保存了吗？', 'renli'),
)


class LuckContextTests(unittest.TestCase):
    def setUp(self):
        self.app = fixture.ReadingStateTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.send = self.app.send

    def test_unbound_explanation_and_correction_keep_only_the_verified_origin(self):
        self.send(ASK, LUCK)
        for gap, (text, mode) in enumerate(TURNS):
            self.send(text, mode=mode)
            self.assertEqual(self.app.calls[-1], dict(LUCK, gap=gap, at=fixture.AT,
                                                       question=ASK, summary=fixture.SHORT))
        self.assertEqual(self.app.db.execute('SELECT count(*) FROM personal_readings').fetchone()[0], 1)
        self.send('再详细说说')
        self.assertIsNone(self.app.calls[-1])

    def test_unrelated_or_replaced_reading_cannot_be_skipped(self):
        for text in ('帮我看看财运', '什么是十神', '他的甲戌大运呢', '换个盘看大运',
                     '换个话题，甲戌是什么', '不用我的资料，只讲大运'):
            with self.subTest(text=text):
                self.send(ASK, LUCK)
                self.send(text, mode='tianji')
                self.send('甲戌之前是什么')
                self.assertIsNone(self.app.calls[-1])

    def test_never_skip_a_personal_reading_from_another_revision(self):
        self.send(ASK, LUCK)
        self.app.set_profile(dict(fixture.PROFILE, minute=3))
        self.send(TURNS[0][0], LUCK)
        self.app.set_profile(fixture.PROFILE)
        self.send('甲戌之前是什么')
        self.assertIsNone(self.app.calls[-1])

    def test_luck_explanation_cannot_revive_an_unrelated_anchor(self):
        self.send('看看我今天的运势', {'focus': ['day']})
        self.send(TURNS[0][0], mode='tianji')
        self.send('再详细说说')
        self.assertIsNone(self.app.calls[-1])

    def test_hidden_explanation_does_not_extend_the_window(self):
        self.send(ASK, LUCK)
        self.send(TURNS[0][0], mode='tianji')
        with self.app.db as con:
            con.execute("""INSERT INTO impression_notes(account,user_message,text)
                           SELECT 'a',id,NULL FROM messages WHERE role='user' AND content=?""",
                        (TURNS[0][0],))
        self.send('甲戌之前是什么')
        self.assertIsNone(self.app.calls[-1])
