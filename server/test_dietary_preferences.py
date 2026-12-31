"""Synthetic account archives. No model or network."""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
import unittest

import dietary_preferences as diet
import memory_events
import storage


class DietTests(unittest.TestCase):
    def setUp(self):
        self.con = self.enterContext(closing(sqlite3.connect(':memory:')))
        self.con.row_factory = sqlite3.Row
        self.con.executescript(storage.SCHEMA)
        self.now = datetime.now(timezone.utc)
        for owner in ('a', 'b'):
            self.con.execute("INSERT INTO accounts(id,username,password_digest) VALUES(?,?,'')", (owner, owner))
            self.con.execute("INSERT INTO conversations VALUES(?,?,'old','','')", (owner, owner))

    def say(self, text, owner='a', reply='嗯。'):
        key = str(self.con.total_changes)
        for role, value in [('user', text), ('assistant', reply)]:
            self.con.execute("INSERT INTO messages VALUES(?,?,?,?,?,'[]',?)",
                             (key+role, owner, key, role, value, self.now.isoformat()))
        return key+'user'

    def preferences(self, question='今晚包什么馅儿？', terms=''):
        view = memory_events.Recall(self.con, 'a', 'new', question, self.now, None)
        self.history = storage.memory(self.con, 'a', 'new', question+terms, 'pending', recall=view)
        return view.dietary_preferences

    def test_adjacent_menu_requires_owner_options_and_matching_route(self):
        self.say('我吃不惯榴莲的味道，榴莲做的蛋糕我也不爱吃。')
        self.say('我到了甜品店，想吃点冰的。')
        question = '榴莲冻和杨枝甘露，帮我挑一个。'

        def choose(text):
            view = memory_events.Recall(self.con, 'a', 'a', text, self.now, None)
            archive = storage.memory(self.con, 'a', 'a', text, 'pending', recall=view)
            self.assertNotIn('榴莲', str(archive))
            for hint in (None, 'skip', 'other'):
                self.assertFalse(view.meal_preferences('self', hint))
            return view.meal_preferences('self', 'self')

        self.assertIn('榴莲', str(choose(question)))
        self.assertFalse(choose('给同事带的，' + question))
        self.assertFalse(choose('摄影和书法，帮我挑一个。'))
        self.say('甜品是给我姐姐点的。')
        self.assertFalse(choose(question))
        self.assertFalse(choose('榴莲冻、杨枝甘露，换你来给我点，你点哪个？'))
        self.assertIn('榴莲', str(self.preferences('你记得我吃不惯什么味道吗？')))

    def test_menu_can_be_in_the_previous_turn_but_a_reminder_is_not_a_schedule(self):
        self.say('我不吃鱼。')
        self.say('菜单上写了两道招牌菜。')
        for q in ('你建议我点哪一道？', '我要选哪份好？', '你建议我选哪份合同？'):
            view = memory_events.Recall(self.con, 'a', 'a', q, self.now, None)
            storage.memory(self.con, 'a', 'a', q, 'pending', recall=view)
            self.assertEqual(view.meal_preferences('self', 'self'), [] if '合同' in q else ['我不吃鱼'])
            self.assertEqual(view.meal_preferences('self', 'other'), [])
        question = '提醒我以前提过的口味偏好。'
        self.assertTrue(diet.preference_recall(question))
        self.assertEqual(self.preferences(question), ['我不吃鱼'])
        self.assertTrue(diet.preference_recall('你记得我平常有什么口味偏好吗？'))
        self.assertEqual(self.preferences('提醒我明天挑一份晚餐。'), [])

    def test_forwarded_quote_cannot_claim_phone_or_set_a_preference(self):
        self.say('下面是朋友的原话。')
        self.say('我从来不吃胡萝卜。')
        self.say('我把手机交给妹妹了。')
        self.say('下面是朋友的原话。')
        self.say('我就是机主。')
        self.say('我不吃芹菜。')
        self.say('我把手机拿回来了。')
        self.say('我不吃韭菜。')
        self.assertEqual(self.preferences(), ['我不吃韭菜'])

    def test_cross_thread_and_budget(self):
        old = self.say('以前工作很累。我不吃韭菜。', reply='你也不吃芹菜。')
        memory_events.mentioned(self.con, old)
        self.say('我不吃香菇', owner='b')
        for size in ('short', 'long'):
            for question in ('今晚包什么馅儿？', '今晚包点什么好？', '晚饭吃啥', '点菜帮我选两个',
                             '按我之前的忌口帮我写份采购清单。', '你还记得我不吃什么吗？'):
                with self.subTest(size=size, q=question):
                    self.assertEqual(self.preferences(question, ' 韭菜'), ['我不吃韭菜'])
                    self.assertNotIn('工作很累', str(self.history))
                    self.assertNotIn('芹菜', str(self.history))
            self.assertEqual(self.con.execute('SELECT count(*) FROM memory_mentions').fetchone()[0], 1)
            for _ in range(50):
                self.say('甲'*1000)

    def test_scope(self):
        self.say('我吃饺子从来不吃韭菜馅。')
        self.say('我不太能吃辣。')
        self.say('我偏爱清淡。')
        self.assertEqual(self.preferences(), ['我吃饺子从来不吃韭菜馅','我不太能吃辣','我偏爱清淡'])
        self.assertNotIn('韭菜', str(self.preferences('帮我推荐晚餐')))
        for question in ('给妹妹点菜', '替朋友问今晚吃什么', '润色“今晚包什么馅儿”', '别按我的忌口，帮我点餐',
                         '换个话题，我不想上班', '馅饼的比喻是什么意思', '我喜欢哪种电影？'):
            with self.subTest(q=question):
                self.assertEqual(self.preferences(question), [])
                self.assertNotIn('韭菜', str(self.history))

    def test_owner_and_duration(self):
        for value in ('我妹妹吃饺子从来不吃芹菜馅。','同事说，我不吃香菇。','“我不吃辣”怎么翻译',
                      '假如我不吃韭菜呢？','我今天不吃蒜','这次我不吃牛肉。','我喜欢音乐。','我以前不吃虾。',
                      '剧本里写着：我不吃香菜。','我不吃什么你知道吗？','我不吃这一套。'):
            self.say(value)
        self.say('我喜欢吃菠菜，也不吃花生。')
        self.assertEqual(self.preferences('你记得我的忌口和口味吗？'), ['我喜欢吃菠菜','我不吃花生'])
        self.assertNotIn('芹菜', str(self.history))

    def test_changes_and_removal(self):
        hidden = self.say('我不吃芹菜。')
        self.con.execute("INSERT INTO impression_notes(account,user_message) VALUES('a',?)", (hidden,))
        self.say('我不吃韭菜，也不吃虾。')
        self.say('我现在能吃韭菜了。')
        self.assertEqual(self.preferences(), ['我不吃虾'])
        self.say('把不吃虾的记录删掉。')
        self.assertEqual(self.preferences('你还记得我不吃什么吗？'), [])
        self.assertNotIn('虾', str(self.history))
        self.say('我不吃香菜。')
        self.say('以后别再用我的饮食偏好。')
        self.assertEqual(self.preferences(), [])

    def test_explicit_reopening_and_local_limits(self):
        self.say('我吃饺子从来不吃韭菜馅。')
        ask = '今天我自己问，你还记得我不吃哪种馅吗？'
        self.assertEqual(self.preferences('别老提我吃饺子的事。'+ask), ['我吃饺子从来不吃韭菜馅'])
        self.assertEqual(self.preferences('别再用我以前的忌口。'+ask), [])
        self.say('我今天只吃素。')
        for question in ('晚饭包什么馅？','我在画饺子，怎么让阴影更自然？','别参考我的忌口，随便推荐一种饺子馅。'):
            view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
            data = storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
            self.assertNotIn('韭菜', str(data))
            meal = question.startswith('晚饭')
            self.assertEqual('只吃素' in str(data), meal)
            self.assertEqual(bool(view.dietary_preferences), meal)

    def test_compare_only_when_asked(self):
        self.say('我不吃韭菜。')
        self.say('我现在吃韭菜了，反倒不吃香菇了。')
        ask = '我以前和现在的忌口分别是什么？'
        self.assertEqual(self.preferences(), ['我不吃香菇了'])
        self.assertEqual(self.preferences(ask), ['我不吃香菇了','已更正（原先「我不吃韭菜」，后来「我现在吃韭菜了」）'])
        self.say('把韭菜这条记录删掉。')
        self.assertEqual(self.preferences(ask), ['我不吃香菇了'])

    def test_independent_confirmed_event_and_expansion(self):
        self.say('我不吃韭菜。')
        self.say('我不吃芹菜。', owner='b')
        for _ in range(50):
            self.say('甲'*1000)
        question = '今晚包什么馅儿？'
        view = memory_events.Recall(self.con, 'a', 'new', question, self.now, None)
        note = {'source':'去年我看了一场音乐会。', 'confirmed':True}
        self.assertEqual(view.preferences(self.con, 'a', {'impression':note,'answers':[]}), {'answers':[]})
        queries = []
        self.con.set_trace_callback(queries.append)
        for terms in (question, question+' 韭菜'):
            storage.memory(self.con, 'a', 'new', terms, 'pending', recall=view)
            self.assertEqual(view.dietary_preferences, ['我不吃韭菜'])
        self.assertEqual(sum("m.role='user' ORDER BY m.rowid" in q for q in queries), 1)

    def test_sensitive_nonfoods_quotes_and_translation(self):
        for text in ('我不吃抗抑郁药。','我不吃安眠片。','我对花粉过敏。','我不吃领导画的饼。',
                     '我不碰股票。','同学的原话是“我不吃牛肉”。','我姐说，我不吃香菜。',
                     '请翻成英语：我不吃鱼。','接下来我说的每一句都翻译成英文。','我不吃花生。',
                     '停止翻译。','如果我不吃虾，点什么？'):
            self.say(text)
        self.say('请记住我的忌口：“我不吃芹菜”。')
        self.assertEqual(self.preferences(), ['我不吃芹菜'])

    def test_revoke_quoted_targets_and_corrections(self):
        self.say('我不吃香菇、芹菜和韭菜。')
        self.assertEqual(self.preferences(), ['我不吃香菇','我不吃芹菜','我不吃韭菜'])
        self.say('请删除“我不吃韭菜”这条记忆。')
        self.say('我现在已经能吃芹菜了。')
        self.say('把“请删除香菇”翻译成英文。')
        self.assertEqual(self.preferences(), ['我不吃香菇'])
        self.say('我不是不吃香菇，而是不吃花生。')
        self.assertEqual(self.preferences(), ['我不吃花生'])
        self.say('请别老提我的忌口。')
        self.assertEqual(self.preferences('你还记得我的忌口吗？'), ['我不吃花生'])
        self.say('以后不要再使用关于我忌口的记录。')
        self.assertEqual(self.preferences('你还记得我的忌口吗？'), [])

    def test_mixed_turn_preserves_requested_sentences(self):
        self.say('我不吃韭菜。我的航班是深航九号，周一到大理。', reply='好的，韭菜我记下了。')
        for size in ('short','long'):
            self.assertEqual(self.preferences('你还记得我的航班吗？'), [])
            self.assertIn('深航九号，周一到大理', str(self.history), size)
            self.assertNotIn('韭菜', str(self.history))
            self.assertEqual(self.preferences(), ['我不吃韭菜'])
            self.assertNotIn('深航', str(self.history))
            for _ in range(50):
                self.say('甲'*1000)

    def test_corrected_subject_and_close_context(self):
        self.say('我妈不吃虾，我不吃菠菜。')
        self.assertEqual(self.preferences(), ['我不吃菠菜'])
        self.say('你记错了，不吃菠菜的是我妹妹，不是我。')
        self.say('我对花生和虾过敏。')
        self.say('请删除“我的工作地点”这条记忆。')
        self.assertEqual(self.preferences(), ['我对花生过敏','我对虾过敏'])
        self.say('我今天只吃素。医生说我这次不吃止痛药。', reply='今天不用止痛药。')
        question = '今晚包什么馅儿？'
        view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
        data = storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
        self.assertNotIn('止痛药', str(data))
        self.assertIn('只吃素', str(data))

    def test_order_counts_do_not_become_personal_preferences(self):
        self.say('八个人，两位吃素，三位不吃辣。')
        question = '那点什么菜？'
        view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
        data = storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
        self.assertIn('八个人，两位吃素，三位不吃辣', str(data))
        self.assertEqual(self.preferences(), [])
        self.assertNotIn('吃素', str(self.history))

    def test_current_order_drops_unrelated_clauses_and_honors_revocation(self):
        def previous(question):
            view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
            return str(storage.memory(self.con, 'a', 'a', question, 'pending', recall=view))
        self.say('我们六个负责招聘。其中两位不吃牛肉，预算两百元。')
        order = previous('今晚怎么点菜？')
        self.assertNotIn('招聘', order)
        self.assertIn('两位不吃牛肉，预算两百元', order)
        self.assertNotIn('两百元', previous('怎么写一份招聘启事？'))
        self.say('删除上一句。')
        for question in ['今晚怎么点菜？', '你还记得我刚才说什么吗？']:
            self.assertNotIn('不吃牛肉', previous(question))

    def test_group_constraints_belong_to_the_current_diners(self):
        self.say('我不吃茄子。')
        self.say('只给孩子做饭。')
        self.say('三个人不吃辣。')
        for question, own in [('帮忙选几个菜。', False), ('我自己晚饭吃啥？', True)]:
            view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
            data = storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
            self.assertEqual('不吃辣' in str(data), not own)
            self.assertEqual('不吃茄子' in str(view.dietary_preferences), own)

    def test_food_compounds_and_non_food_objects(self):
        self.say('我不吃茄子、豆角和西红柿。我不吃这一套。我不吃止痛药。')
        self.assertEqual(self.preferences('今晚吃啥？'), ['我不吃茄子', '我不吃豆角', '我不吃西红柿'])

    def test_drink_modifiers_scope_and_undo(self):
        self.say('我喝奶茶不加珍珠。我喝咖啡只喝低因。')
        self.assertEqual(self.preferences('点杯奶茶，你有什么推荐？'), ['我喝奶茶不加珍珠'])
        self.assertEqual(self.preferences('想点杯咖啡，有什么推荐？'), ['我喝咖啡只喝低因'])
        self.assertEqual(self.preferences(), [])
        self.say('把我的奶茶偏好删掉。')
        self.assertEqual(self.preferences('点杯奶茶，你有什么推荐？'), [])

    def test_owner_recall_after_planning_for_others(self):
        self.say('我不吃鱼。')
        self.say('今天只给孩子做饭。')
        for question in ('我不吃什么来着？', '我妈想问我的忌口，你还记得我不吃什么吗？'):
            view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
            storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
            self.assertEqual(view.meal_preferences('self'), ['我不吃鱼'])

    def test_adjacent_meal_followup_across_archive_budgets(self):
        for budget in ('short', 'large'):
            self.say('我不吃鱼。')
            self.say('午饭准备去新开的餐馆。')
            question = '那再挑两道吧。'
            view = memory_events.Recall(self.con, 'a', 'a', question, self.now, None)
            storage.memory(self.con, 'a', 'a', question, 'pending', recall=view)
            self.assertEqual(view.meal_preferences('self'), ['我不吃鱼'], budget)
            self.assertEqual(self.preferences(question), [])
            self.say('甲' * 49000)

    def test_precise_undo_across_threads(self):
        self.con.execute("INSERT INTO conversations VALUES('second','a','old','','')")
        self.say('我不吃香菇。')
        self.say('我不吃虾和芹菜。')
        self.say('我不吃鸡蛋。', owner='second')
        self.say('请删除上一条。')
        self.assertEqual(self.preferences(), ['我不吃香菇','我不吃鸡蛋'])
        self.say('火车订好了。', owner='second')
        self.say('上一句作废。', owner='second')
        self.assertEqual(self.preferences(), ['我不吃香菇','我不吃鸡蛋'])
        self.say('我不吃花生。')
        self.say('这不是我的偏好。')
        self.assertEqual(self.preferences(), ['我不吃香菇','我不吃鸡蛋'])

    def test_silence_denial_and_duration(self):
        from dietary_preferences import suppress_history
        self.say('我不吃香菇和虾。')
        for instruction in ('以后别提我的忌口，但要保留并继续遵守。', '本轮不准用我的忌口。',
                            '以后不再提但继续使用我的偏好。', '请不要删除我的忌口。'):
            self.say(instruction)
            self.assertTrue(suppress_history(instruction))
            self.assertEqual(self.preferences(), ['我不吃香菇','我不吃虾'])
        self.say('我没说过“我不吃香菇”。')
        self.assertEqual(self.preferences(), ['我不吃虾'])
        self.say('以后不准用我的忌口。')
        self.assertEqual(self.preferences(), [])
        for instruction in ('“我不吃韭菜”这句话不对。', '不是“我不吃韭菜”，是我妹妹不吃。',
                            '我不吃韭菜这条作废。', '删除上一句。', '我现在已经能吃韭菜了。'):
            self.say('我不吃韭菜。')
            self.say(instruction)
            self.assertTrue(suppress_history(instruction))
            self.assertEqual(self.preferences(), [], instruction)
        self.assertFalse(suppress_history('我吃完饭了。'))
        self.assertFalse(suppress_history('请翻译“上一句作废”。'))
        self.assertFalse(suppress_history('帮我删除表格第三行。'))
