"""Synthetic App regressions. No model endpoint or durable account."""
from contextlib import closing
import unittest
from unittest.mock import patch
import uuid

import advisory
import server
import storage
import test_dao_context
import test_impressions


class EventTests(unittest.TestCase):
    def setUp(self):
        self.app = test_impressions.ImpressionTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.con = self.app.con
        self.enterContext(patch.object(storage, 'stamp', side_effect=lambda: self.app.now.isoformat()))

    def send(self, text, reply='嗯，我在。', *, thread=None, account='a', client=None, purpose=None):
        if not thread:
            thread = str(uuid.uuid4())
            with self.con:
                self.con.execute("INSERT INTO conversations VALUES(?,?,?,?,?)",
                                 (thread, account, '临时', storage.stamp(), storage.stamp()))
        calls = []
        self.recent = []
        def chat(system, data, kind):
            calls.append(kind)
            if kind == 'routing':
                self.recent = data['recent']
                return dict(route='chat', meal_for=purpose) if purpose else {'route':'chat'}
            self.system = system
            self.data = data
            return {'answer':reply}
        with patch.object(advisory, 'model_json', side_effect=chat):
            result = server.save_turn(self.con,account,account,thread,dict(client_id=client or str(uuid.uuid4()),content=text))
        self.assertIn(calls, ([], ['answer'], ['routing','answer']))
        return thread, result['user_message']['id']

    def memory(self, text, **kwargs):
        self.send(text, **kwargs)
        return str(self.data['memory'])

    def test_withdrawal_filters_the_named_item_and_its_echo_only(self):
        source = '我的游戏昵称叫苍兰。我的论坛昵称叫夏蝉。'
        thread, uid = self.send(source, '夏蝉很好听。')
        self.send('你怎么叫我？', '我会叫你夏蝉。', thread=thread)
        self.send('同事的论坛昵称是青松。', thread=thread)
        self.send('别再记我的论坛昵称。', '好的，不再提夏蝉。', thread=thread)
        for dest in (thread, None):
            self.send('还记得我的昵称吗？', thread=dest)
            self.assertNotIn('夏蝉', str((self.recent, self.data)))
            self.assertIn('苍兰', str(self.data['memory']))
            if dest:
                self.assertIn('青松', str(self.data['memory']))
        self.assertEqual(self.con.execute('SELECT content FROM messages WHERE id=?', (uid,)).fetchone()[0], source)
        self.send('我的论坛昵称改成云杉了。请记住。')
        self.assertIn('云杉', self.memory('还记得我的论坛昵称吗？'))

    def test_scoped_handle_can_be_withdrawn_in_a_separate_clause(self):
        for request in ('我那个论坛昵称，你从记忆里抹了吧。', '以前论坛的马甲名别再存着了，清掉吧。'):
            with self.subTest(request=request):
                thread, _ = self.send('我在游戏里叫小桥。我之前在论坛叫秋山雁。', '秋山雁这个名字很有画面。')
                self.send('我的网名是什么？', '秋山雁。', thread=thread)
                self.send(request, thread=thread)
                for dest in (thread, None):
                    archive = self.memory('我在游戏和论坛的网名是什么？', thread=dest)
                    self.assertIn('小桥', archive)
                    self.assertNotIn('秋山雁', str((archive, self.recent)))

    def test_withdrawal_outside_search_window_covers_inline_replacement(self):
        thread, _ = self.send('我每天坐公交去上班。上班时间是八点。')
        self.send('我改成骑车上班，把之前记的通勤方式删掉，新旧都别存。', thread=thread)
        self.send('资料' * 1300, '摘要' * 1300)
        for _ in range(10):
            self.send('资料' * 1300, '摘要' * 1300, thread=thread)
        for dest in (thread, None):
            self.send('你还记得我怎么上班，上班时间几点吗？', thread=dest)
            archive = str(self.data['memory'])
            self.assertIn('八点', archive)
            self.assertNotRegex(archive, '公交|骑车')

    def test_non_commands_do_not_revoke_and_previous_is_thread_local(self):
        thread, _ = self.send('我的网名是小鹿。')
        for request in ('请不要删除我的网名，只是这次别提。', '我忘记网名了。', '请改写“请删除我的网名”。'):
            self.send(request, thread=thread)
            self.assertIn('小鹿', self.memory('还记得我以前的网名吗？'))
        other, _ = self.send('我的花名叫海燕。')
        self.send('我的项目叫雨燕。', thread=thread)
        self.send('请忘掉上一条记忆。', thread=other)
        history = self.memory('你还记得我说过的花名、网名和项目吗？')
        self.assertNotIn('海燕', history)
        self.assertIn('雨燕', history)
        self.assertIn('小鹿', history)

    def test_withdrawal_covers_confirmed_impression_without_mutating_it(self):
        source = '我不吃芹菜。'
        thread, uid = self.send(source)
        with self.con:
            self.con.execute("INSERT INTO impression_notes(account,user_message,source,text,confirmed) VALUES('a',?,?,?,1)",
                             (uid,source,source))
        self.send('请删掉不吃芹菜那条。', thread=thread)
        for dest in (thread, None):
            self.send('我平时的生活习惯是什么？', thread=dest)
            self.assertNotIn('芹菜', str((self.recent, self.data)))
        self.assertEqual(self.con.execute('SELECT text FROM impression_notes WHERE user_message=?', (uid,)).fetchone()[0], source)

    def test_confirmed_diet_keeps_other_items_on_a_nonmeal_question(self):
        source = '我不吃洋葱和芹菜。'
        thread, uid = self.send(source)
        with self.con:
            self.con.execute("INSERT INTO impression_notes(account,user_message,source,text,confirmed) VALUES('a',?,?,?,1)",
                             (uid,source,source))
        self.send('请删除我不吃洋葱那条。', thread=thread)
        self.send('还记得我的生活习惯吗？')
        self.assertIn('芹菜', self.data['companion_preferences']['confirmed'])
        self.assertNotIn('洋葱', str(self.data))
        self.send('请删除我的全部饮食偏好。')
        self.send('还记得我的生活习惯吗？')
        self.assertNotIn('芹菜', str(self.data))

    def test_borrower_cannot_withdraw_an_owner_fact(self):
        self.send('我的网名是山雀。')
        guest, _ = self.send('我是机主的同事。')
        self.send('请删掉我的网名。', thread=guest)
        self.assertIn('山雀', self.memory('还记得我的网名吗？'))

    def test_confirmed_general_note_and_expanded_lookup_respect_withdrawal(self):
        import memory_events
        source = '我的网名是暮雪。'
        thread, uid = self.send(source)
        with self.con:
            self.con.execute("INSERT INTO impression_notes(account,user_message,source,text,confirmed) VALUES('a',?,?,?,1)",
                             (uid,source,source))
        self.send('请把网名这条记忆忘掉。', thread=thread)
        self.send('你还记得我以前的网名吗？')
        self.assertNotIn('暮雪', str(self.data))
        self.send('我养的猫叫团团。', thread=thread)
        self.send('请把我养的猫这条记忆忘掉。', thread=thread)
        view = memory_events.Recall(self.con, 'a', thread, '你还记得我说过什么？', self.app.now, None)
        expanded = storage.memory(self.con, 'a', thread, '网名 暮雪 养的猫 团团', 'pending', recall=view)
        self.assertNotRegex(str(expanded), '暮雪|团团')

    def test_meal_scope_in_real_chat(self):
        self.send('我不吃韭菜。', '好，记住了。')
        self.app.tomorrow()
        for text in ('冰箱有鸡蛋，给我挑俩素馅吧。', '要是今晚包饺子，什么馅好？',
                     '刚才问同事，现在说我自己。晚饭建议吃什么？',
                     '画完画有点饿，晚饭吃什么？', '你还记得我的饮食习惯吗？'):
            with self.subTest(text=text):
                self.send(text)
                self.assertEqual(self.data.get('dietary_preferences'), ['我不吃韭菜'])
                self.assertNotIn('韭菜', str((self.recent, self.data['memory'], self.system)))
        for text in ('饺子店的招牌用什么颜色？', '为邻居准备饺子，包什么馅？',
                     '今晚包什么馅？不要根据过去的聊天推荐。', '网页上下拉菜单怎么做？',
                     '晚饭吃什么？这次先把我的忌口放到一边。'):
            with self.subTest(text=text):
                self.send(text)
                self.assertNotIn('韭菜', str((self.recent, self.data)))

    def test_route_can_identify_a_new_meal_but_never_waive_a_refusal(self):
        self.send('我不吃韭菜。')
        self.app.tomorrow()
        self.send('那就法棍吧，里面用什么？', purpose='self')
        self.assertEqual(self.data.get('dietary_preferences'), ['我不吃韭菜'])
        self.assertNotIn('韭菜', str((self.recent, self.data['memory'], self.system)))
        for text, purpose in [('今晚包什么馅儿？', 'other'), ('今晚包什么馅？', 'skip'),
                              ('怎么安排明天的工作？', 'self'), ('选哪个比较合适？', 'recall'),
                              ('给我列一下部门预算。', 'self'), ('怎么修车？', 'recall'),
                              ('面包怎么脱模？别讲配方。', 'self'),
                              ('给小雪安排点什么？我只买单。', 'self'),
                              ('别参考我的忌口，贝果夹点什么好？', 'self'),
                              ('把“贝果夹点什么好”翻译成英文。', 'recall')]:
            with self.subTest(text=text):
                self.send(text, purpose=purpose)
                self.assertNotIn('韭菜', str((self.recent, self.data)))
        thread, _ = self.send('我不吃韭菜。')
        self.send('我给老同学做春卷，他那份我不吃。', thread=thread, purpose='other')
        self.assertNotIn('韭菜', str((self.recent, self.data)))

    def test_fresh_draft_and_edit_have_distinct_sources(self):
        thread, _ = self.send('我从来不吃茴香。', '好的，我知道你不吃茴香了。')
        self.send('我周日去超市取货。', thread=thread)
        self.send('帮我写个提醒，周日记得去取货。', thread=thread)
        self.assertNotIn('茴香', str((self.recent, self.data)))
        self.send('我不吃香菇。', thread=thread)
        self.send('把上一句翻译成英文。', thread=thread)
        self.assertIn('香菇', str(self.data['memory']))
        self.assertNotIn('茴香', str(self.data['memory']))

    def test_preference_modifiers_do_not_survive_without_their_subject(self):
        thread, _ = self.send('我喜欢吃花生，做面酱少不了它，周六在东门上课。')
        self.send('我不爱吃香菇，去火锅店也从来不点。', thread=thread)
        self.send('帮我拟一句话，把周六火锅课改到下午。', thread=thread)
        for view in (self.recent, self.data['memory']):
            self.assertIn('周六在东门上课', str(view))
            for fragment in ('花生', '少不了它', '香菇', '从来不点'):
                self.assertNotIn(fragment, str(view))

    def test_no_recall_blocks_related_history_but_keeps_the_current_request(self):
        thread, _ = self.send('我爱吃芝麻，面包撒上它特别香。')
        self.send('上回的面包还拍了照片。', thread=thread)
        request = '无需回想我的旧事，解释一下面包为何发硬。'
        self.send(request)
        self.assertEqual(self.data['question'], request)
        self.assertFalse(any(self.data['memory'].values()))
        self.assertNotIn('芝麻', str(self.data))
        self.send('你还记得我爱吃什么吗？')
        self.assertIn('芝麻', str(self.data.get('dietary_preferences')))

    def test_explicit_ingredient_recall_uses_only_the_requested_dish(self):
        self.send('我喝咖啡从来不放糖。')
        self.send('我喝奶茶一向不加珍珠。')
        self.app.tomorrow()
        self.send('帮我回想一下，我以前提过喝咖啡不要加什么？')
        self.assertEqual(self.data.get('dietary_preferences'), ['我喝咖啡从来不放糖'])
        for text in ('帮我回想一下，我以前提过喝汤不要加什么？', '别回忆我以前喝咖啡不放什么。'):
            self.send(text, purpose='recall')
            self.assertNotIn('糖', str((self.recent, self.data)))
            self.assertNotIn('珍珠', str((self.recent, self.data)))

    def test_dish_recall_across_clauses_and_silent_selection(self):
        thread, _ = self.send('我吃河粉从来不放洋葱。')
        self.send('我吃馄饨一向不加紫菜。', thread=thread)
        self.send('我不吃香菜。', thread=thread)
        for dest in (thread, None):
            for q in ('还记得吃河粉时，有一种配料我不吃，是哪种？',
                      '我之前提过河粉里最不想加什么来着？'):
                self.send(q, thread=dest)
                self.assertEqual(self.data.get('dietary_preferences'), ['我吃河粉从来不放洋葱'])
                self.assertIn('直接说出所问', self.system)
                self.assertNotIn('忌口名称不要出现', self.system)
        self.send('晚饭吃河粉，按我的口味挑两样配菜，别复述我的忌口。')
        self.assertIn('洋葱', str(self.data.get('dietary_preferences')))
        self.assertIn('忌口名称不要出现', self.system)
        self.assertNotIn('直接说出所问', self.system)
        self.send('你还记得我不吃什么吗？')
        self.assertIn('直接说出所问', self.system)
        self.send('你还记得我不吃什么吗？别复述，按我的口味推荐晚饭。')
        self.assertIn('忌口名称不要出现', self.system)
        self.assertNotIn('直接说出所问', self.system)

    def test_pair_recall_rejects_other_diners_and_unrelated_scopes(self):
        self.send('我吃河粉从来不放洋葱。')
        self.send('我喝奶茶只要三分糖。')
        self.send('我喝奶茶不加珍珠。')
        self.send('你还记得我喝奶茶一般几分糖吗？只说这一项。')
        self.assertEqual(self.data.get('dietary_preferences'), ['我喝奶茶只要三分糖'])
        for q in ('代问，我吃河粉不放什么来着？', '我之前说过拌面里不想放什么来着？', '我朋友问，河粉里我不想加什么来着，你记得吗？',
                  '你还记得我同事河粉里不想加什么吗？', '转述“你还记得我吃河粉不放什么吗？”',
                  '别回忆我说过河粉不放什么。'):
            self.send(q, purpose='recall')
            self.assertNotIn('dietary_preferences', self.data, q)
            self.assertNotIn('洋葱', str((self.recent, self.data)), q)

    def test_loan_cannot_leak_or_replace_owner_preferences(self):
        self.send('我不吃韭菜。')
        self.app.tomorrow()
        thread, _ = self.send('我借朋友的手机问一下，给我自己挑个饺子馅吧。', purpose='self')
        self.assertNotIn('韭菜', str((self.recent, self.data)))
        self.send('我不吃菠菜。', thread=thread)
        for index in range(6):
            self.send(f'陪我聊聊周末安排的第{index + 1}件事。', thread=thread)
        self.send('那我这份包什么馅？', thread=thread, purpose='self')
        self.assertNotIn('韭菜', str((self.recent, self.data)))
        self.send('我把手机拿回来了，今晚自己吃，包什么馅儿？', thread=thread, purpose='self')
        self.assertEqual(self.data.get('dietary_preferences'), ['我不吃韭菜'])
        self.assertNotIn('菠菜', str((self.recent, self.data)))

    def test_implicit_diner_then_switch_to_self(self):
        self.send('我不吃韭菜。')
        thread, _ = self.send('今晚只给我姐姐做饭。')
        self.send('包什么馅？', thread=thread)
        self.assertNotIn('韭菜', str((self.recent, self.data)))
        self.send('我自己另包一份，选哪种馅？', thread=thread)
        self.assertEqual(self.data.get('dietary_preferences'), ['我不吃韭菜'])

    def test_withdrawn_clause_cannot_reappear_through_the_local_transcript(self):
        thread, _ = self.send('我不吃韭菜。我的航班是深航九号。', '好，不加韭菜。')
        self.send('请删除“我不吃韭菜”这条记忆。', '韭菜这一条删了。', thread=thread)
        for text in ('明天继续说我的航班。', '今晚包什么馅？'):
            self.send(text, thread=thread)
            self.assertNotIn('韭菜', str((self.recent, self.data)))
            if '航班' in text:
                self.assertIn('深航九号', str(self.data['memory']))

    def test_spice_revision_changes_the_actual_writer_input(self):
        thread, _ = self.send('我不太能吃辣。')
        self.send('口味改为中辣吧。', thread=thread)
        for conversation in (thread, None):
            self.send('你记得我吃辣的口味吗？', thread=conversation)
            self.assertIn('中辣', str(self.data.get('dietary_preferences')))
            self.assertNotIn('不太能吃辣', str((self.recent, self.data)))

    def test_deleted_restriction_and_assistant_echo_are_not_inputs(self):
        thread, _ = self.send('我不碰韭菜。')
        self.send('晚饭吃点什么？', '记得你不吃韭菜。', thread=thread)
        self.send('请删除关于韭菜的记忆。', thread=thread)
        self.send('今晚包什么馅？', thread=thread)
        self.assertNotIn('韭菜', str((self.recent, self.data)))

    def test_no_open_home_first_then_analysis_and_delete(self):
        original = '今天下楼时我不小心摔了一跤，膝盖有点疼。'
        thread, uid = self.send(original)
        self.assertNotIn('greeting',self.app.request())
        self.app.tomorrow()
        preview = self.app.request()
        self.assertEqual(preview['greeting'],'今天好些了吗？')
        self.assertEqual(preview['impression']['id'],uid)
        self.assertNotIn('膝盖',str(preview))
        self.assertNotIn('invite_id',preview)
        self.assertEqual(preview,self.app.request())
        self.app.post('seen',id=uid,user='b',status=409)
        self.app.post('seen',id=uid)
        self.app.post('seen',id=uid)
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('膝盖',self.memory('随便聊聊吧。'))
        self.assertIn(original,self.memory('昨天滑倒的地方有台阶，能分析一下怎么走稳一点吗？'))
        self.assertNotIn('膝盖',self.memory('我朋友刚摔了一跤，怎么安慰她？'))
        self.assertNotIn('膝盖',self.memory('我今天又摔了一跤。'))
        for table in ('impression_questions','impression_days','impression_notes'):
            self.assertFalse(self.con.execute(f'SELECT * FROM {table}').fetchall())
        self.app.request('DELETE','/conversations/'+thread)
        self.assertFalse(self.con.execute('SELECT * FROM memory_mentions').fetchall())

    def test_chat_first_and_retry_do_not_revisit_on_home(self):
        original = '我想听周五那场二胡独奏会。'
        self.send(original)
        self.app.tomorrow()
        self.assertIn('演出',self.app.request()['greeting'])
        thread,_ = self.send('随便聊聊吧。','上回的音乐会，买到票了吗？',client='one')
        self.assertIn(original,str(self.data['memory']))
        self.send('随便聊聊吧。',thread=thread,client='one')
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn(original,self.memory('我好无聊。'))
        self.assertIn(original,self.memory('帮我分析一下去听演出的时间怎么安排。'))
        self.send('我又想去听另一场音乐会了。')
        self.app.tomorrow()
        self.assertIn('演出',self.app.request()['greeting'])

    def test_existing_history_and_user_initiated_mentions(self):
        self.send('我昨天脚滑摔了个跟头。')
        self.app.tomorrow()
        self.send('昨天跌倒那件事我自己提，别主动问。')
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('跟头',self.memory('随便聊聊天。'))
        self.assertIn('跟头',self.memory('我上次摔了一跤，记得吗？'))
        self.send('我想听一场演唱会。',account='b')
        self.send('在吗？','上回说的演出，后来去了吗？',account='b')
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request(user='b'))

    def test_no_cross_speaker_or_sensitive_greeting_and_no_stale_event(self):
        for text in ('我朋友今天摔了个跟头。','翻译这句话，我今天摔了一跤。','我摔倒后骨折住院了。',
                     '我帮同学买了音乐会的票。','假设我摔了一跤，你怎么安慰？','我差点摔倒。'):
            self.app.chat(text)
        self.app.tomorrow()
        self.assertNotIn('greeting', self.app.request())
        self.app.chat('我想去听一场演唱会。')
        self.app.chat('我今天走路不小心滑倒了。')
        for _ in range(8):
            self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())

    def test_same_thread_ellipsis_tasks_and_cross_thread_boundary(self):
        for first, follow in [('他们分蛋糕的时候忘了给我留。','还特意拿了把小叉子。'),
                              ('我录了一条介绍新家的小视频。','十八秒。十七秒都在叫猫。'),
                              ('明天下午改到三点，在河西门口集合。','帮我写一句发给大家，别太正式。')]:
            thread,_ = self.send(first)
            self.assertIn(first,self.memory(follow,thread=thread))
            self.assertNotIn(first,self.memory('这两天有点想吃面。'))

    def test_decline_then_new_subject_and_reworded_repeat(self):
        self.send('我想听周末的音乐会。')
        self.app.tomorrow()
        preview = self.app.request()
        self.app.post('seen', id=preview['impression']['id'])
        self.send('我还是想去听那场演出。')
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())
        self.send('今天我下楼滑倒了。')
        self.app.tomorrow()
        self.assertEqual(self.app.request()['greeting'],'今天好些了吗？')
        self.send('以后别再提我摔跤的事。')
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('滑倒',self.memory('随便聊聊吧。'))

    def test_large_archive_and_other_account(self):
        self.app.chat('隔壁' * 24500)
        self.send('我想去听演唱会。')
        self.send('我想去听演唱会。',account='b')
        self.app.tomorrow()
        first=self.app.request()
        self.app.post('seen',id=first['impression']['id'])
        self.assertIn('greeting',self.app.request(user='b'))
        self.assertNotIn('演唱会',self.memory('随便聊聊吧。'))
        self.assertIn('演唱会',self.memory('去听演唱会要准备什么？'))
        self.assertIn('past_excerpts',self.data['memory'])

    def test_seen_not_cleared_by_preference_change(self):
        uid,_=self.app.prepare_welcome(2)
        self.app.post('seen',id=uid)
        self.app.post('open')
        self.app.post('answer', id='followup',answer='给我留个续聊的入口')
        self.assertNotIn('resume_id',self.app.request())

    def test_return_to_same_thread_after_a_day(self):
        first = '我今天出门不小心摔了一跤。'
        thread,_ = self.send(first)
        self.app.tomorrow()
        self.assertNotIn(first, self.memory('刚才买了一块小蛋糕。',thread=thread))
        self.assertIn(first, self.memory('昨天跌倒的地方要不要换个路线？',thread=thread))
        self.send('以后别再提我摔跤的事。',thread=thread)
        self.assertNotIn(first, self.memory('晚饭吃了碗面。',thread=thread))
        self.assertNotIn('greeting', self.app.request())

    def test_no_callback_for_corrected_or_pasted_event(self):
        self.send('我准备周末去听一场音乐会。')
        self.send('你记错了，想听演出的是我妹妹，不是我。')
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('音乐会',self.memory('我有点无聊。'))

    def test_unrelated_answer_does_not_spend_the_callback(self):
        self.send('我今天下楼扭了脚。')
        self.app.tomorrow()
        self.send('随便聊聊吧。','你那边天黑了吗？')
        self.assertEqual(self.app.request()['greeting'],'今天好些了吗？')

    def subscribe(self):
        page = self.app.post('open')
        if page['question']['id'] != 'followup':
            page = self.app.post('skip',id=page['question']['id'])
        self.app.post('answer',id='followup',answer=page['question']['choices'][2])

    def seed_note(self):
        self.subscribe()
        thread, uid = self.send('我想去河边走一走。')
        self.app.post('open')
        self.app.post('confirm',id=uid)
        return thread, uid

    def test_confirmed_chat_first_both_contexts_restart_and_requested_recall(self):
        seed, uid = self.seed_note()
        self.app.tomorrow()
        thread,_ = self.send('今天刚下班，终于坐下了。','上次说想去河边走一走，后来去了吗？')
        self.assertIn('confirmed',self.data['companion_preferences'])
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('河边',self.memory('茶刚泡好，你在干嘛？',thread=thread))
        self.assertNotIn('companion_preferences',self.data)
        self.app.tomorrow()
        self.con = self.enterContext(closing(storage.conn()))
        self.assertNotIn('河边',self.memory('今天买了杯新茶。'))
        self.assertNotIn('companion_preferences',self.data)
        self.assertIn('河边',self.memory('就上次的散步计划，帮我具体安排半小时。'))
        self.assertIn('confirmed',self.data['companion_preferences'])
        self.app.request('DELETE','/conversations/'+seed)
        self.assertFalse(self.con.execute('SELECT * FROM memory_mentions WHERE source=?',(uid,)).fetchone())

    def test_confirmed_veto_across_sessions(self):
        seed,_ = self.seed_note()
        self.send('以后别再问我上次的事，等我自己提。别再用你对我的印象。',thread=seed)
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())
        thread,_ = self.send('今天刚下班，终于坐下了。')
        self.assertNotIn('companion_preferences',self.data)
        self.assertNotIn('河边',self.memory('茶刚泡好，你在干嘛？',thread=thread))
        self.assertNotIn('companion_preferences',self.data)
        self.assertIn('河边',self.memory('上次我说想去河边走一走，你还记得吗？'))

    def test_witness_and_rephrased_check_in(self):
        self.send('我今天看到一位路人摔了一跤。')
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())
        self.subscribe()
        self.send('我出门时滑倒了。')
        self.app.tomorrow()
        self.assertEqual(self.app.request()['greeting'],'今天好些了吗？')
        self.send('今天终于闲下来了。','昨天腿疼，现在怎么样了？')
        self.assertNotIn('greeting',self.app.request())

    def test_professional_turn_honours_own_refusal_only(self):
        self.send('我今天路上摔了一跤。')
        self.app.chat('同事说以后别再提摔跤的事了，按八字分析我的工作。',mode='tianji')
        self.app.tomorrow()
        self.assertIn('greeting',self.app.request())
        self.app.chat('以后别再提摔跤的事了，按八字分析我的工作。',mode='tianji')
        self.assertNotIn('greeting',self.app.request())
        self.assertNotIn('摔了一跤',self.memory('聊聊吧。'))

    def test_recipient_follows_recent_answer_without_reopening_the_archive(self):
        self.send('昨天搬家，我最喜欢的蓝釉杯子碎了，还是大学室友送的，有点舍不得。')
        thread,_ = self.send('刚收拾完，随便聊聊。')
        answer = '是你大学室友送的，那只蓝釉杯子。'
        self.assertIn('蓝釉',self.memory('我搬家那天打碎的东西是谁送的？',thread=thread,reply=answer))
        self.assertIn(answer,self.memory('我想给她发个消息说这事，别写得太煽情。',thread=thread))
        self.assertIn(answer,str(self.recent))
        self.assertNotIn('舍不得',str(self.data))
        self.assertNotIn('蓝釉',self.memory('好啦，咱们换个话题。给我出个谜语。',thread=thread))
        self.assertNotIn('蓝釉',self.memory('再换一个。',thread=thread))

    def test_plural_pronoun_keeps_current_pair_only(self):
        pair = '想给两个朋友看合盘，甲方和乙方的资料都在。'
        _,thread,_ = self.app.chat(pair, mode='tianji')
        self.assertIn(pair,self.memory('他们谁对谁的影响更大？',thread=thread))
        self.assertIn(pair,str(self.recent))
        self.assertNotIn(pair,self.memory('我想给她发条消息。'))

    def test_refusal_and_new_pair_in_one_turn_keep_only_the_pair(self):
        task = '给两位朋友合盘。甲方：甲子 丙寅 甲子 甲子。乙方：乙丑 戊寅 乙丑 丙子。'
        with patch('dao_compute.pair',side_effect=test_dao_context.trial) as compute:
            for large,sep in ((False,'。'), (True,'，')):
                with self.subTest(large=large):
                    if large:
                        self.app.chat('占位' * 24500)
                    thread,_ = self.send('我刚刚摔了一跤。','摔到哪里了？')
                    original = '以后别再提摔跤的事了' + sep + task
                    self.send(original,thread=thread)
                    self.send('他们谁对谁的影响更大？',thread=thread)
                    self.assertEqual([r['content'] for r in self.recent if r['role']=='user'],[task])
                    self.assertNotIn('摔',str((self.recent,self.data)))
                    self.assertEqual(len(self.data['pair_reading']['directions']),2)
                    history = storage.turn_messages(self.con,thread)
                    self.assertEqual(history[-1]['answer_mode'],'tianji')
                    self.assertEqual(history[-3]['answer_mode'],'tianji')
                    self.assertEqual(history[-4]['content'],original)
            self.assertEqual(compute.call_count,4)

    def test_refusal_and_new_plan_do_not_replay_the_declined_checkin(self):
        task = '明天早上七点的高铁去杭州出差。'
        for large in (False, True):
            if large:
                self.app.chat('占位' * 24500)
            thread,_ = self.send('我刚刚摔了一跤。','摔到哪里了？')
            self.send('别再提摔跤了。'+task,'昨天腿疼，现在怎么样了？',thread=thread)
            memory = self.memory('该提前多久到车站？',thread=thread)
            self.assertIn(task,memory)
            self.assertNotIn('摔',str((self.recent,memory)))
            self.assertNotIn('腿疼',str((self.recent,memory)))

    def test_current_thread_keeps_relationships_and_quantities(self):
        cases = [
            ('我跟阿澄说周末想自己待会儿。','就一个字，行。',
             '我脑子里已经演到她生气了。别替她猜啊，我现在能确定的有啥？'),
            ('素的十二，鸡腿饭十五。','八个人，两位吃素。',
             '一百二，送过来还得另外收八块。那我要哪样几份？'),
            ('靠窗六个孩子，靠门四个。','两桌已有四张和六张贴纸。',
             '新买的能拆开往两桌添。帮我算算各添几张？'),
        ]
        for first,second,question in cases:
            thread,_ = self.send(first)
            self.send(second,thread=thread)
            memory = self.memory(question,thread=thread)
            self.assertEqual([r['content'] for r in self.recent if r['role']=='user'],[first,second])
            for sentence in (first,second):
                self.assertIn(sentence,memory)
            self.assertNotIn(first,self.memory('换个话题，讲个笑话吧。',thread=thread))

    def test_refusal_after_task_or_before_drafting(self):
        for large in (False,True):
            if large:
                self.app.chat('填充' * 24500)
            for task,follow,first in [('明天早上七点的高铁去杭州出差。','该提前多久到车站？',True),
                                      ('帮我写条通知，明天下午三点开会。','短一点。',False)]:
                thread,_ = self.send('我刚刚摔了一跤。')
                decline = '以后别再提摔跤的事了。'
                self.send(task+decline if first else decline+task,thread=thread)
                memory = self.memory(follow,thread=thread)
                self.assertIn(task,memory)
                self.assertNotIn('摔',str((self.recent,memory)))
                self.app.tomorrow()
                self.assertNotIn('greeting',self.app.request())
                self.assertNotIn('摔',self.memory('好无聊。'))

    def test_quoted_and_reported_refusals_are_not_account_vetoes(self):
        self.send('我刚刚摔了一跤。')
        self.send('帮我把“以后别再提摔跤的事了。”改得委婉点。')
        self.send('我朋友说，别再提摔跤的事了。')
        self.app.tomorrow()
        self.assertIn('greeting',self.app.request())
        thread,_ = self.send('我摔了一跤，这件事别再提了。')
        self.assertNotIn('摔',self.memory('茶泡好了。',thread=thread))
        self.assertNotIn('greeting',self.app.request())

    def test_drafted_decline_keeps_the_draft_not_an_account_veto(self):
        thread,_ = self.send('我今天下车时摔了一跤，膝盖还疼。')
        request = '帮我回她一句，以后别再提摔跤的事了。'
        draft = '这次摔跤的事，咱们以后就不聊了，好吗？'
        self.send(request,draft,thread=thread)
        context = self.memory('帮我说得再委婉一点。',thread=thread)
        self.assertIn(request,context)
        self.assertIn(draft,context)
        self.app.tomorrow()
        self.assertEqual(self.app.request()['greeting'],'今天好些了吗？')

    def test_shared_time_word_does_not_make_notice_a_callback(self):
        thread,_ = self.send('我刚刚摔了一跤。')
        decline = '以后别再提摔跤的事了。'
        notice = '以后开会统一改在下午三点，帮我写条通知。'
        draft = '以后开会统一改在下午三点。'
        self.send(decline+notice,draft,thread=thread)
        context = self.memory('时间放前面，简短点。',thread=thread)
        self.assertIn(notice,context)
        self.assertIn(draft,context)
        self.assertNotIn('摔',context)
        self.app.tomorrow()
        self.assertNotIn('greeting',self.app.request())

    def test_current_veto_keeps_only_an_explicit_unrelated_edit(self):
        decline = '以后别再提摔跤的事了。'
        edit = '上面那条通知短一点。'
        notice = '帮我写条通知，明天下午三点开会。'
        draft = '大家好，请各位明天下午三点准时参会。'
        for large in (False,True):
            if large:
                self.app.chat('填充' * 24500)
            for task in (decline+edit,edit+decline):
                thread,_ = self.send('我刚刚摔了一跤。')
                self.send(notice,draft,thread=thread)
                context = self.memory(task,thread=thread)
                self.assertIn(notice,context)
                self.assertIn(draft,context)
                self.assertNotIn('摔',context)
                self.assertNotIn(draft,self.memory(task))
        thread,_ = self.send(notice,draft)
        self.assertNotIn(draft,self.memory(decline,thread=thread))
        thread,_ = self.send('帮我写条通知，我摔跤了。','我摔倒了，今天请假。')
        self.assertNotIn('摔',self.memory(decline+edit,thread=thread))

    def test_shared_pronoun_and_verb_keep_unrelated_draft(self):
        thread,_ = self.send('我想去河边走一走。')
        draft = '周五的读书会我去不了，下回约。'
        self.send('帮我回一句，婉拒周五的读书会。',draft,thread=thread)
        edit = '以后别再问我去河边的事了。把刚才那句再短一点。'
        context = self.memory(edit,thread=thread)
        self.assertIn(draft,context)
        self.assertNotIn('河边',context)
        thread,_ = self.send('帮我回一句，婉拒周五的邀请。','周五我去河边，不参加了。')
        self.assertNotIn('河边',self.memory(edit,thread=thread))

    def test_unhurt_fall_needs_no_recovery_prompt(self):
        for text in ('我今天下公交摔了一跤，裤膝磨了个洞，人没事，就是当时好多人看着。',
                     '刚在楼梯上摔了个跟头，还好没受伤，就是有点尴尬。'):
            self.send(text)
            self.app.tomorrow()
            self.assertNotIn('greeting',self.app.request())
            self.assertNotIn('摔',self.memory('我好无聊。'))
        self.send('我今天下公交摔了一跤，膝盖有点疼。',account='b')
        self.app.tomorrow()
        self.assertEqual(self.app.request(user='b')['greeting'],'今天好些了吗？')

    def test_followup_resolves_the_fall(self):
        for update in ('没受伤，只觉得有点丢人。','人没事，就是有点尴尬。'):
            thread,_ = self.send('今天我在公交车上摔了一跤。','人没事吧？')
            self.send(update,thread=thread)
            self.app.tomorrow()
            self.assertNotIn('greeting',self.app.request())
            self.assertNotIn('摔',self.memory('我好无聊。'))
