"""Fact extraction only. Request routing has its own independent tests."""
import unittest

import dietary_preferences as diet


class FactTests(unittest.TestCase):
    def facts(self, *history, question='帮我选个晚餐'):
        view = diet.DietaryMemory(question, True)
        if view.allowed:
            for text in history:
                view.observe('a', text)
        return list(view.active.values())

    def test_durable_diet_and_ingredients(self):
        for text in ('我个人一向不吃苤蓝菜根', '我是长期吃纯素的', '我一直是素食主义者',
                     '我平常只喝无糖饮品', '我自己是从来不喝咖啡', '我一直不吃鱼腥草'):
            with self.subTest(text=text):
                self.assertTrue(diet.dietary_turn(text))
                self.assertEqual(self.facts(text), [text])

    def test_reassigned_habit(self):
        self.assertEqual(self.facts('我从来不喝牛奶。','刚刚弄错了，那是我朋友的习惯。我自己不喝红茶。'),
                         ['我自己不喝红茶'])
        self.assertEqual(self.facts('我不喝豆浆。','我现在可以喝豆浆了。'), [])
        self.assertEqual(self.facts('我不喝绿茶。','不喝绿茶的是我姑姑，不是我。'), [])

    def test_revoke_before_answer_and_afterward(self):
        initial = ['我从来不吃花生。','明天有聚餐。']
        revoke = '旧的忌口作废，我已经没有忌口了。'
        self.assertEqual(self.facts(*initial, question=revoke+'晚餐点什么？'), [])
        self.assertEqual(self.facts(*initial, revoke), [])
        self.assertEqual(self.facts(*initial, '我同事已经不忌口了。'), ['我从来不吃花生'])
        self.assertEqual(self.facts(*initial, '如果我没有忌口了呢？'), ['我从来不吃花生'])

    def test_non_food_and_fiction(self):
        for text in ('我不喝止咳糖浆','我不吃抗抑郁药','我不吃维生素','我不喝药水','我不喝氨基酸',
                     '我不吃身份证号','我不吃密码','我不碰客户资料','我不吃回头草',
                     '小说里，我从来不喝牛奶。','假设我不喝咖啡。','妹妹说，我长期吃素。',
                     '请帮我写一句，我不喝奶茶。','今天我只喝白开水。'):
            with self.subTest(text=text):
                self.assertEqual(self.facts(text), [])

    def test_colloquial_food_and_inverted_quantities(self):
        for text in ('我从小到大都不碰牛肉', '我一贯不喜欢吃纳豆', '我平常一粒花生也不吃',
                     '我海鲜一口都不吃', '我向来一滴牛奶都不喝', '我不爱吃苤蓝'):
            with self.subTest(text=text):
                self.assertTrue(diet.dietary_turn(text))
                self.assertEqual(self.facts(text), [text])

    def test_dish_specific_choices(self):
        for text, request in (('我喝奶茶一向不加珍珠','帮我挑杯奶茶'),
                              ('我吃米粉从来都不放香菜','还记得我吃粉不加什么吗？')):
            with self.subTest(text=text):
                self.assertTrue(diet.dietary_turn(text))
                self.assertEqual(self.facts(text, question=request), [text])
                self.assertEqual(self.facts(text, question='我买个蛋糕，挑什么口味？'), [])
        self.assertEqual(self.facts('我不吃蔓越莓干','我说反了，那个习惯是我表妹的。我自己不吃花生。'), ['我自己不吃花生'])
        self.assertEqual(self.facts('我喝咖啡从来不放牛奶', '先前喝咖啡的习惯是我室友的。', question='来一杯咖啡？'), [])

    def test_reject_nonfood_even_with_food_syntax(self):
        for text in ('我一口中药也不喝', '我一向不吃亏','我不爱吃抗生素', '我不喜欢吃密码',
                     '我一口保健品也不吃','我的同事一口虾也不吃', '写个故事，我一贯不吃鸡蛋',
                     '我吃胶囊一直不加糖','我喝止咳糖浆一直不加奶'):
            with self.subTest(text=text):
                self.assertEqual(self.facts(text, question='我喜欢喝什么饮品？'), [])

    def test_time_and_focus_survive_correction(self):
        view = diet.DietaryMemory('帮我选个晚餐', True)
        view.observe('a', '我打小就不碰洋葱，做什么都不放。')
        self.assertEqual(view.preferences(), ['我打小就不碰洋葱'])
        view.observe('a', '刚刚那条说反了，作废。我从小就不吃的是芹菜。')
        self.assertEqual(view.preferences(), ['我从小就不吃的是芹菜'])
        view.observe('a', '我现在能吃芹菜了。')
        self.assertEqual(view.preferences(), [])

    def test_scoped_ingredients_follow_one_meal_only(self):
        view = diet.DietaryMemory('我这份挑什么口味？', True)
        view.observe('a', '我这么多年吃米粉都不碰花生。我喝豆浆一直不放糖。')
        self.assertEqual(view.preferences(), [])
        self.assertEqual(view.preferences('我想订一份米粉。'), ['我这么多年吃米粉都不碰花生'])
        self.assertEqual(view.preferences('给我来杯豆浆。'), ['我喝豆浆一直不放糖'])
        self.assertEqual(view.preferences('我在看米粉的广告文案。'), [])
        self.assertEqual(view.preferences('他准备点一份米粉。'), [])
        other = diet.DietaryMemory('想买个蛋糕，挑什么口味？', True)
        other.observe('a', '我吃米粉从来不加花生。')
        self.assertEqual(other.preferences('点一碗米粉。'), [])

    def test_general_beverage_and_dish_limits(self):
        source = '我喝东西一向不加椰果。'
        self.assertEqual(self.facts(source, question='帮我挑杯果茶。'), [source[:-1]])
        self.assertEqual(self.facts(source, question='给我点个晚饭。'), [])
        self.assertEqual(self.facts('我多年来吃烤肉从不蘸辣酱。', question='记得我吃烤肉的口味吗？'),
                         ['我多年来吃烤肉从不蘸辣酱'])
        for text in ('我吃胶囊从来不碰咖啡。','我喝药水一直不放糖。','我玩游戏从来不碰黄瓜。'):
            self.assertEqual(self.facts(text, question='我以前说过什么忌口？'), [])

    def test_avoidance_needs_food_evidence(self):
        for text in ('我一向不喜欢花生，买蛋糕会避开它。', '我讨厌莲蓉，买面包都会挑出来。'):
            first = text.split('，')[0]
            self.assertTrue(diet.dietary_turn(first))
            self.assertEqual(self.facts(text), [first])
        self.assertEqual(self.facts('我一向不喜欢花生，这个角色不好看。'), [])
        self.assertEqual(self.facts('我不喜欢花生，我妈买面包都避开它。'), [])

    def test_habit_evidence_and_food_shapes(self):
        for source in ('我从不吃牛肉丸，吃汤面也会挑出来', '我平常不碰坚果碎，做点心从来不加',
                       '我很喜欢草莓，经常拿来拌麦片', '我特别爱核桃，常拿它配牛奶'):
            with self.subTest(text=source):
                fact = source.split('，')[0]
                self.assertTrue(diet.dietary_turn(fact))
                if '喜欢' in fact or '爱' in fact:
                    self.assertTrue(diet.dietary_turn(source.split('，')[1]))
                self.assertEqual(self.facts(source), [fact])
        for source in ('我很喜欢草莓，指的是她的昵称', '我很喜欢草莓，我姐姐会拿它配牛奶',
                       '我一贯不吃保健丸，吃饭时也会挑出来','我今天特别喜欢草莓，经常放进酸奶'):
            self.assertEqual(self.facts(source), [], source)

    def test_habitual_condition_preserves_scope(self):
        for source, subject in (('我吃乌冬面常常不加姜末','乌冬面'),('我吃卷饼一直不蘸辣酱','卷饼'),
                                ('我喝咖啡通常不放可可粉','美式')):
            with self.subTest(source=source):
                self.assertEqual(self.facts(source, question=f'替我选一份{subject}'), [source])
                self.assertEqual(self.facts(source, question='帮我买杯果茶'), [])
        for text in ('我喝果汁一向不加口红', '我吃安眠药一直不加白糖','我吃保健品常常不碰蒜泥','我喝咖啡每次不加药粉',
                     '我点文件总是不加盐','我吃披萨一直不加处方药'):
            self.assertEqual(self.facts(text, question='你记得我说过的忌口吗？'), [], text)

    def test_time_fronting_and_cross_thread_correction(self):
        for delimiter in ('。','，'):
            view = diet.DietaryMemory('帮我买早餐', True)
            view.observe('old', '我一直不吃玉米。')
            view.observe('here', f'之前那条忌口我已经没有了{delimiter}现在我常年不吃的是红薯。')
            self.assertEqual(view.preferences(), ['现在我常年不吃的是红薯'])
            view.observe('here','刚才叫你别用我的偏好，是说那一次。')
            self.assertEqual(view.preferences(), ['现在我常年不吃的是红薯'])

    def test_lift_the_referenced_item_then_update(self):
        old = '我历来不爱吃洋葱，做汤会挑出来。'
        updated = '现在我不吃的只有茄子。'
        self.assertEqual(self.facts(old), [old.split('，')[0]])
        self.assertEqual(self.facts('我不吃蒜。', old, '之前提过的不爱吃的那个我现在吃惯了。'+updated),
                         ['我不吃蒜', updated[:-1]])
        self.assertEqual(self.facts(old, '之前提过的不爱吃的那个我现在吃惯了。'+updated,
                                    '请删掉茄子的记录。'), [])
        self.assertEqual(self.facts(old, '我现在已经吃惯洋葱了。'), [])
        for other in ('以前那样我妹妹吃惯了。', '如果我吃惯了呢？', '我只是今天吃了一口。'):
            self.assertEqual(self.facts(old, other), [old.split('，')[0]])

    def test_drink_temperature_is_part_of_the_scope(self):
        source = '我喝冷饮通常不放糖。'
        for question in ('帮我选杯冰果茶', '想喝冷咖啡，怎么搭？'):
            self.assertEqual(self.facts(source, question=question), [source[:-1]])
        for question in ('给我推荐一杯热咖啡', '天气很冷，我要杯茶','天冷想喝果汁。','冰箱里有牛奶吗？'):
            self.assertEqual(self.facts(source, question=question), [])
        self.assertEqual(self.facts('我喝温饮从来不加止咳糖浆。', question='温牛奶怎么喝？'), [])

    def test_scoped_dessert_and_experience(self):
        self.assertEqual(self.facts('我历来不爱吃绿豆糕，甜点总避开这一样。'), ['我历来不爱吃绿豆糕'])
        self.assertEqual(self.facts('我历来不喜欢吃消炎药。'), [])

    def test_own_exception_after_correcting_a_previous_owner(self):
        old = '我不吃青椒。'
        update = '之前讲的是我妹妹，我现在什么都吃，只是不碰芹菜。'
        self.assertEqual(self.facts(old, update), ['我不碰芹菜'])
        self.assertEqual(self.facts(old, update, '我现在能吃芹菜了。'), [])
        self.assertEqual(self.facts(old, update, '请删除上一条。'), [])
        self.assertEqual(self.facts(old, '我什么都能吃，不过我妈不吃菠菜。'), [])
        self.assertEqual(self.facts(old, '我自己都能吃，唯独今晚不吃肉。'), [])
        self.assertEqual(self.facts(old, '同事说“我都能吃，唯独不吃肉”。'), [old[:-1]])

    def test_exclusive_beverage_change_is_scoped_and_durable(self):
        before = '我的果茶平时只喝豆奶的。'
        after = '以前的搭配改了，我现在喝果茶只加牛奶。'
        q = '请推荐一杯果茶'
        self.assertEqual(self.facts(before, question=q), [before[:-1]])
        self.assertEqual(self.facts(before, after, question=q), ['我现在喝果茶只加牛奶'])
        self.assertEqual(self.facts(before, '我今天喝果茶只加牛奶。', question=q), [before[:-1]])
        self.assertEqual(self.facts(before, '以前的口味暂时改了，我现在喝果茶只加牛奶。', question=q), [before[:-1]])
        self.assertEqual(self.facts(before, after, '请删掉上一条。', question=q), [])
        self.assertEqual(self.facts(before, after, question='怎么点咖啡？'), [])

    def test_named_restriction_and_food_stem(self):
        for fact in ('我的忌口是不碰苤蓝', '我常年不吃鱼头'):
            self.assertEqual(self.facts(fact), [fact])
        for fact in ('我的忌口是不吃安眠药', '我的忌口是不碰密码', '我从小不吃苦头'):
            self.assertEqual(self.facts(fact), [])
