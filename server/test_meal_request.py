"""Offline boundary checks for deciding whether food preferences can help."""
import unittest

import dietary_preferences as diet


class MealRequestTests(unittest.TestCase):
    def test_food_choice_from_actions_and_quantities(self):
        for q in ('麦饼卷起来，里面放啥？', '帮我调一碗蘸料。', '我打算点两杯果茶，推荐一下。', '选两道当地菜。',
                  '我一般吃饭都避开哪些食材？', '那家店开门了，替我点三道吧。'):
            with self.subTest(q=q):
                self.assertTrue(diet.meal_request(q))
                self.assertTrue(diet.allows(q))

    def test_recipient_is_independent_of_the_person_asking(self):
        for q, who in [('给我搭个早餐。', 'self'), ('给我妈搭个早餐。', 'other'),
                       ('只给朋友买饮料，我自己不喝。', 'other'),
                       ('不是给同学，给我自己选份晚餐。', 'self'),
                       ('这次给阿宁做晚饭，给我推荐两道。', 'other')]:
            with self.subTest(q=q):
                self.assertTrue(diet.meal_request(q))
                self.assertEqual(diet.diner(q), who)
                self.assertEqual(diet.allows(q), who == 'self')

    def test_reference_to_food_is_not_always_a_request(self):
        for q in ('帮我为小说里的主角设计菜单。', '挑个奶茶广告的标题。', '我去咖啡店，帮我选本书。',
                  '不用再给我推荐饮料了。', '吃什么药好？', '翻译“你想吃什么”。'):
            self.assertFalse(diet.meal_request(q), q)
        self.assertFalse(diet.allows('不参考我的忌口，帮我点外卖。'))

    def test_followup_requires_an_immediate_matching_context(self):
        q = '那再挑两道吧。'
        self.assertTrue(diet.meal_followup(q, ['我去新开的餐馆。']))
        for recent in ([], ['我给父亲选晚餐。'], ['设计餐厅广告。'], ['我在餐厅。', '聊点别的吧。']):
            self.assertFalse(diet.meal_followup(q, recent), recent)
        for text in ('帮我挑两道题。', '你帮我选两道题', '在店里选两道题。'):
            self.assertFalse(diet.meal_request(text))
            self.assertFalse(diet.meal_followup(text, ['我正在点菜。']))

    def test_adjacent_dish_and_elliptical_preparation(self):
        for text in ('馄饨皮已经买好了，拌点什么进去才好吃？', '豆奶冲好了，我嫌甜，怎么调一调？',
                     '中午打算煮粥，到市场买些啥来煮？'):
            self.assertTrue(diet.meal_request(text), text)
        self.assertTrue(diet.meal_followup('上面放什么好呢？', ['刚做了一份沙拉。']))
        for text in ('早餐之后，怎么做简历？', '晚饭之后去买哪种书？', '火锅照片怎么调色？',
                     '我在饭店，帮我选一部电影。', '我不想吃饭，想有人陪我。'):
            self.assertFalse(diet.meal_request(text), text)
            self.assertFalse(diet.meal_followup(text, ['我想喝杯茶。']), text)

    def test_diner_overrides_background_but_declining_a_share_does_not(self):
        for text in ('给小周一个人挑些菜，我自己不分。', '这份给隔壁叔叔的，我不吃，配什么浇头？',
                     '小张的那份沙拉怎么调？'):
            self.assertEqual(diet.diner(text), 'other', text)
            self.assertFalse(diet.allows(text), text)
        for text in ('不用顾及朋友，我这碗怎么调？', '他的他自己选，给我这份配个菜。',
                     '你还记得我平常喝咖啡有什么习惯吗？'):
            self.assertEqual(diet.diner(text), 'self', text)
            self.assertTrue(diet.allows(text), text)
        self.assertFalse(diet.allows('不管我自己的口味，帮我挑个早餐。'))

    def test_opt_out_has_priority_over_meal_selection(self):
        for text in ('别再看以前的聊天，选个晚餐。', '不要翻我的记录，推荐一款。',
                     '不许调取过去的信息。配什么菜？', '不考虑我的喜好，喝什么？',
                     '别查我说过的，给我挑个早餐。'):
            self.assertFalse(diet.allows(text), text)
            self.assertFalse(diet.meal_followup(text, ['正在点餐。']), text)
        for text in ('查下我以前的记录，哪种食材我不吃？', '我不喝牛奶，选杯茶吧。'):
            self.assertTrue(diet.allows(text), text)

    def test_solo_diner_and_recipient(self):
        for text in ('阿明单独吃，给我挑个搭配。', '这顿我不吃，选什么？',
                     '东西寄给小梁，帮我挑一种。'):
            self.assertFalse(diet.allows(text), text)
        for text in ('今晚一个人吃，帮我挑两样。', '给我想个适合我吃的早点。',
                     '小李自己吃，我这份怎么配？', '同事已经买了，这杯给我喝。'):
            self.assertTrue(diet.allows(text), text)

    def test_combining_food_topic_with_a_choice(self):
        for text in ('我这碗面搁哪两样浇头？', '奶茶加什么料好？', '帮我凑几样小菜。',
                     '中午喝粥，拿什么佐餐？', '混合坚果怎么搭？'):
            self.assertTrue(diet.meal_request(text), text)
        for text in ('分析结果怎么调整？', '在咖啡店哪款电脑好？', '明天晨会拿什么讲？', '我在粥店，给我凑几个书名。', '哪两样家具好？'):
            self.assertFalse(diet.meal_request(text), text)

    def test_preference_owner_and_recipient_are_distinct(self):
        for text in ('照你知道的我的忌口，推荐个晚餐。',
                     '按你记下的我平时的口味，给我选个早餐。'):
            self.assertEqual(diet.diner(text), 'self', text)
            self.assertTrue(diet.allows(text), text)
        for text in ('给妹妹挑午餐，按你记得的我的口味就好。',
                     '照你记得的我同事的口味选份午饭。'):
            self.assertFalse(diet.allows(text), text)

    def test_serving_and_topping_can_be_separate(self):
        for text in ('美式里面加什么更好喝？', '这是我的豆奶，上面撒点啥？',
                     '你记不记得哪种调味品我平时不用？', '还记得我吃火锅一般不放什么吗？'):
            self.assertTrue(diet.meal_request(text), text)
        self.assertFalse(diet.meal_request('客厅装成美式，怎么搭？'))

    def test_drafting_does_not_authorize_personalization(self):
        for text in ('给我写个提醒，明天选份早餐。', '帮我拟一条点奶茶的通知。',
                     '记个备忘，明天买什么菜到时再说。'):
            self.assertFalse(diet.meal_request(text), text)
            self.assertFalse(diet.possible_meal(text), text)
            self.assertFalse(diet.allows(text), text)
        self.assertTrue(diet.meal_request('帮我写份下周早餐菜单。'))

    def test_recipe_components_follow_a_food_task(self):
        for text in ('想炖点汤，搭什么蔬菜好？', '晚餐喝粥，跟哪样菜一起煮合适？',
                     '给我配壶茶。', '自己做一罐果酱，按我的喜好列下食材清单。'):
            self.assertTrue(diet.meal_request(text), text)
            self.assertTrue(diet.allows(text), text)
        self.assertTrue(diet.meal_followup('按我的喜好列一下原料。', ['准备自己做蔬菜汤。']))
        for text in ('我想做陶罐，按我的喜好列原料。', '午餐课起个标题，别列配料。',
                     '汤已经煮好，怎么洗锅？'):
            self.assertFalse(diet.meal_request(text), text)

    def test_final_consumer_overrides_the_purchaser(self):
        for text in ('我自己点，不用帮同事选。', '阿文自己买了，剩下两杯都是我喝。选哪种茶？',
                     '同事不用了，晚餐就我吃，选什么？'):
            self.assertEqual(diet.diner(text), 'self', text)
            self.assertTrue(diet.allows(text), text)
        self.assertTrue(diet.allows('帮我代选一份午餐。'))
        for text in ('我只负责代选，给我推荐份午餐。', '只帮小邓点餐，按我的喜好推荐。',
                     '两杯不是我喝，给我选种果茶。', '帮我配壶茶，别把我平时的口味算进去。'):
            self.assertFalse(diet.allows(text), text)

    def test_diner_asking_for_options_by_qualities(self):
        for q in ('午餐就我一个人吃，有没有清爽的凉拌菜？','我自己吃早餐，有哪些不费时的粥？'):
            self.assertTrue(diet.meal_request(q), q)
            self.assertTrue(diet.allows(q), q)
        for q in ('我自己吃早餐，有没有这道菜的照片？','我自己吃午饭，有哪些省事的洗碗方法？',
                  '给朋友准备午餐，有没有简单的凉拌菜？','别参考我以前的喜好，我自己吃午餐，有没有清爽的汤？'):
            self.assertFalse(diet.meal_request(q) and diet.allows(q), q)

    def test_fronted_dish_and_current_preference(self):
        for q in ('她下周才到。粥我一个人吃，帮我挑一个。', '照目前的口味给我推荐一份晚餐。'):
            self.assertTrue(diet.meal_request(q) and diet.allows(q), q)
        for q in ('粥别人喝，我不喝，推荐一个。', '不用回忆我说的忌口，推荐晚饭吧。',
                  '别想之前的口味，选个汤。','如果我不吃肉，怎么点菜？','转述“粥我自己喝，怎么选？”'):
            self.assertFalse(diet.meal_request(q) and diet.allows(q), q)
