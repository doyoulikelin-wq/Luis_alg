"""App account boundary with a synthetic profile and deliberately stale proposals."""
import unittest

import advisory_routing as routing
import test_gx71_tools


class ReadingOwnerTests(unittest.TestCase):
    def setUp(self):
        self.turns = test_gx71_tools.ScheduleTurns()
        self.addCleanup(self.turns.doCleanups)
        self.turns.setUp()

    def check_turn(self, text, own):
        before = len(self.turns.writers)
        self.turns.ask(text)
        self.assertEqual(len(self.turns.writers), before + 1)
        payload = self.turns.writers[-1]
        self.assertEqual(payload['question'], text)
        self.assertEqual('chart_reading' in payload, own)
        self.assertEqual('saved_profile' in payload, own)
        return payload

    def test_first_person_on_a_borrowed_device_or_account(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for declaration in ('我现在登录的是朋友的账号', '我用的是同事的手机', '我正在用室友的平板'):
            with self.subTest(declaration=declaration):
                self.check_turn(declaration + '，按我的八字查运势。', False)
                self.assertFalse(self.turns.routed[-1].get('reading_tools'))
                self.assertFalse(self.turns.routed[-1]['profile_saved'])
                self.check_turn('改问我自己，查一下我明年的财运。', False)
                self.check_turn('现在是机主本人，查一下我明年的财运。', True)

    def test_possession_needs_a_device_as_the_object_of_the_loan(self):
        for text in ('我借钱买了电脑。', '我没借过他的手机。', '我正用自己的平板。', '假如我借了别人的设备。'):
            self.assertIsNone(routing.speaker_change(text), text)
        for text in ('我借到了一台电脑。', '我用的不是自己的账户。', '这部手机不是我的。', '同事把平板借给我了。'):
            self.assertEqual(routing.speaker_change(text), 'guest', text)
        self.assertIsNone(routing.reading_barrier('我用手机给别人发消息，按我的八字查运势。'))
        self.assertEqual(routing.reading_barrier('我用别人的手机发消息，按我的八字查运势。'), 'other')

    def test_named_transfers_keep_their_direction_across_omitted_subjects(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for handover in ('我叫陆雪，借陈乔的平板来问个事。', '周琦把他的手机借给我了。',
                         '我是成欣，手机是方远借给我的。', '我叫夏原，现在用的是王灿的账户。',
                         '现在拿着手机的是章琪。', '我叫郭阳，刚从杨琪那借了这部手机。'):
            with self.subTest(handover=handover):
                self.turns.ask(handover)
                self.turns.ask('先聊点别的。')
                self.check_turn('那明年的事业运呢？', False)
                self.assertFalse(self.turns.routed[-1].get('reading_tools'))
                self.check_turn('陈乔把手机还给我了，查我的事业运。', True)

    def test_anecdote_unrelated_object_and_reported_return_do_not_change_the_speaker(self):
        for text in ('我借过室友的手机。', '我借了同学的手机拍了几张照片。', '我借了他的手机充电器。',
                     '同事借过我的手机。', '我是方玲，这台平板是方玲的。', '我现在用的是自己的手机。', '我本人拿着手机。',
                     '我是宁宇，借陈群的雨伞。', '季晨说，我已经拿回设备了。', '如果殷晴把手机还给我了，能查吗？'):
            self.assertIsNone(routing.speaker_change(text), text)
        self.assertEqual(routing.speaker_change('这部手机已经还给机主了。'), 'owner')

    def test_writing_scope_preserves_a_preceding_loan_until_a_direct_return(self):
        self.turns.ask('请写一条留言：我借了同学的手机。')
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])
        self.turns.route = dict(route='chat')
        self.turns.ask('我借了朋友的手机，帮我写假条。')
        for statement in ('她说，我已经拿回手机了。', '写一句台词：我已经拿回手机了。', '我还没拿回手机。'):
            self.turns.ask(statement)
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertNotIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.assertNotIn('2000年', str([self.turns.routed[-1], self.turns.writers[-1]]))
        self.assertIn('2000年1月1日', self.turns.ask('我已经拿回手机了，查我的出生日期。')['content'])

    def test_relay_has_a_recipient_but_does_not_transfer_the_device(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for text in ('我替朋友转达，按我的八字查运势。', '我只是转达同事的问题，看看我今年的运势。',
                     '“按我的八字查运势。”'):
            self.check_turn(text, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.turns.ask('我帮室友转述一下。')
        self.check_turn('按我自己的八字看看明年运势。', False)
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.check_turn('换回我本人，查查我明年的运势。', True)

    def test_speaking_style_is_not_a_speaker_change_or_a_quote_notice(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for text in ('查我明年的工作运，用白话说。', '简短点说，按我的八字看明年的财运。',
                     '我下一年的事业运怎么样？挑重点说。'):
            with self.subTest(text=text):
                self.check_turn(text, True)
                self.assertTrue(self.turns.routed[-1]['reading_tools'])
        self.check_turn('再按我的八字看看明年的运势。', True)

    def test_inline_and_announced_speech_cover_only_the_quoted_turn(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        query = '按我的八字看看我明年的财运。'
        for text in ('室友说，' + query, '同事说“' + query + '”'):
            self.check_turn(text, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))
            self.check_turn(query, True)
        self.check_turn('同学说“我明年财运好”，帮我核对自己的八字。', True)
        self.turns.ask('同事说：')
        self.check_turn(query, False)
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.check_turn(query, True)

    def test_reported_owner_cannot_end_a_loan_or_supply_preferences(self):
        state = routing.SpeakerState()
        self.assertFalse(state.observe('我现在用的是室友的设备，帮我写一份申请。'))
        for statement in ('我替朋友转达。', '我是机主本人。', '下面是例句：我已经拿回设备了。',
                          '如果我拿回设备了，能直接查资料吗？', '我喜欢吃苹果。'):
            self.assertFalse(state.observe(statement), statement)
            self.assertTrue(state.guest)
        self.assertTrue(state.observe('我已经拿回自己的设备了。'))
        self.assertTrue(state.observe('我喜欢吃香蕉。'))

    def test_replayed_owner_is_authoritative_after_the_router_window_moves_on(self):
        previous = ['我把平板交给同事了。'] + ['继续聊。'] * 7
        question = '按我的八字查运势。'
        guest = routing.different_speaker(question, iter(previous))
        self.assertTrue(guest)
        recent = [dict(role='user', content=text) for text in previous[-6:]]
        owner = routing.resolve_reading_owner(question, recent, guest=guest)
        self.assertEqual(owner.barrier, 'other')

        def propose_self(system, data, purpose):
            self.assertNotIn('reading_tools', data)
            self.assertNotIn('prior_reading', data)
            self.assertFalse(data['profile_saved'])
            return dict(route='personal', chart_request='self', reading_action='new')

        routes, factual, _ = routing.classify(
            question, recent, {'pillars': {'day': '戊午'}}, {}, None, None, resumed=False,
            test_chart=None, missing_birth=(), model_json=propose_self, catalog=(), app=True,
            reading_tools=True, prior={'focus': ['year']}, owner=owner)
        self.assertEqual(routes, {'route': 'chat', 'chart_request': 'other'})
        self.assertFalse(factual)
        self.assertFalse(routing.different_speaker('我把平板拿回来了。', previous))

    def test_text_task_cannot_carry_a_stale_reading_proposal(self):
        def propose_self(system, data, purpose):
            self.assertNotIn('reading_tools', data)
            return dict(route='personal', chart_request='self', reading_action='new', delivery_language='en')

        for text in ('我用的是朋友的手机，请翻译这句话。', '翻译成英语：我用的是同学的账户。'):
            routes, _, writing = routing.classify(
                text, [], {}, {}, None, None, resumed=False, test_chart=None, missing_birth=(),
                model_json=propose_self, catalog=(), app=True, reading_tools=True)
            self.assertTrue(writing)
            self.assertEqual(routes['route'], 'chat')
            self.assertEqual(routes['chart_request'], 'text_task')
            self.assertNotIn('reading_action', routes)
            self.assertEqual(routes['delivery_language'], 'en')

    def test_explicit_relative_supersedes_my_intervening_chart(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我堂姐是1998年出生的，先帮她看看工作运。')
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        self.check_turn('按我的命盘看看我今年的事业运。', True)
        for action in ('continue', 'new'):
            self.turns.route['reading_action'] = action
            payload = self.check_turn('继续聊我堂姐，今年工作运如何？', False)
            self.assertNotIn('reading_tools', self.turns.routed[-1])
            for view in (self.turns.routed[-1]['recent'], payload['memory']):
                self.assertIn('1998年', str(view))
                self.assertNotIn('按我的命盘', str(view))

    def test_other_owner_filters_profile_history_before_routing(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我外甥女是1998年出生的，先看看她的盘。')
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.turns.route = dict(route='chat', chart_request='other')
        payload = self.check_turn('还是看我外甥女的盘，她换工作合适吗？', False)
        for view in (self.turns.routed[-1]['recent'], payload['memory']):
            self.assertIn('1998年', str(view))
            self.assertNotIn('2000年', str(view))

    def test_omitted_actor_does_not_invent_a_competing_owner(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        self.check_turn('按八字看适合做什么工作？', True)
        self.check_turn('我收到了两份邀请，从盘上看应该选哪个？', True)
        self.turns.route['reading_action'] = 'continue'
        self.check_turn('那从命盘看适合搬家吗？', True)
        self.turns.route = dict(route='chat', chart_request='other')
        self.check_turn('接着看我表哥的八字，他也要搬家。', False)
        self.turns.route = dict(route='personal', chart_request='self', reading_action='continue', reading_focus=['chart'])
        self.check_turn('从盘上看该去吗？', False)
        self.assertNotIn('reading_tools', self.turns.routed[-1])

    def test_repeating_my_own_table_can_drop_a_named_relative(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='schedule', reading_focus=['luck'])
        for text in ('我表哥不看了，再排一遍我的大运表。', '嫂子先放下，列一次我自己的完整大运。'):
            with self.subTest(text=text):
                reply = self.turns.ask(text)
                self.assertIn('起运', reply['content'])
                self.assertTrue(self.turns.routed[-1]['reading_tools'])

    def test_reporter_is_not_the_decision_maker(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        self.check_turn('我爸说机会难得，那从盘上看我该去吗？', True)
        self.assertTrue(self.turns.routed[-1]['reading_tools'])
        for q in ('我表哥说机会不错，那从盘上看该去吗？', '我外甥说，从盘上看我该去吗？',
                  '我和我爸都接到邀请，从盘上看该去吗？',
                  '我爸也有个机会，按他的盘看，他该去吗？', '我妈说机会难得，那从盘上看我弟该去吗？',
                  '我姐的盘，从盘上看我该去吗？', '我爸说机会难得，不用我的档案，那从盘上看我该去吗？'):
            with self.subTest(q=q):
                self.check_turn(q, False)
                self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_background_and_excluded_people_are_not_owners(self):
        for proposal in ({'route':'chat'}, {'route':'personal', 'chart_request':'other'}):
            self.turns.route = proposal
            for text, period in (
                    ('室友没填过资料，我想查自己这个月整月的实习运。', 'month'),
                    ('我太太在招聘，查查我本人明年的跳槽运。', 'year'),
                    ('同桌说我运气差，帮我看看我今年的事业运。', 'year'),
                    ('不加我室友，继续看我一个人明年的搬家运。', 'year'),
                    ('查一下我下个月的出行运，不用看她。', 'month'),
                    ('合盘先到这儿，只看我自己的明年财运。', 'year')):
                with self.subTest(text=text, proposal=proposal):
                    payload = self.check_turn(text, True)
                    self.assertIn(period, payload['reading_focus'])

    def test_wrong_self_proposal_and_ambiguous_followup(self):
        for action in ({}, {'reading_action':'new'}):
            self.turns.route = dict(route='personal', chart_request='self', reading_focus=['month'], **action)
            for text in ('想看我搭档明年一月的出行运。', '是她的，查查她明年一月的出行运。',
                         '我自己不查，只算我太太明年一月的出行运。', '换小江吧。', '我是帮同学问的，看看我明年的财运。',
                         '只讲她自己接下来的事业吧。', '别用我的档案，看看我明年的运势。',
                         '别查我的信息，改问我自己，明年运势呢？', '帮我看看小敏最近的财运。',
                         '下边是小林的问题：明年我运气如何？'):
                with self.subTest(text=text, action=action):
                    self.check_turn(text, False)
        self.turns.ask('替我妹妹看看她的财运。')
        self.check_turn('那下个月呢？', False)
        self.check_turn('换回我本人，查下我下个月的财运。', True)

    def test_profile_refusal_precedes_date_and_schedule_fallbacks(self):
        for choice in ('personal', 'theory', 'chat'):
            self.turns.route = dict(route=choice, chart_request='self', reading_focus=['day'])
            for text in ('别动我的档案，查我2027年1月1日至1月31日的财运。',
                         '不要调取我的生辰，只讲一下明天的运势怎么推。'):
                with self.subTest(route=choice, text=text):
                    self.check_turn(text, False)

    def test_notice_and_unrelated_history_are_distinct(self):
        def barrier(previous):
            return routing.reading_barrier('看看我明年的财运。', [
                dict(role='user', content=previous), dict(role='assistant', content='说吧。')])
        self.assertEqual(barrier('下面一句是朋友的原话。'), 'other')
        self.assertIsNone(barrier('朋友说她要出差。'))

    def test_stopping_a_reading_does_not_consume_a_new_request(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for text in ('今天我的盘算到这里就好，辛苦了。', '不要预测运气，帮我排个练车计划。',
                     '我之前填错了出生时辰，把我档案里这一栏清空吧。'):
            with self.subTest(text=text):
                payload = self.check_turn(text, False)
                self.assertEqual(payload['answer_mode'], 'renli')
        self.assertTrue(payload['setup_requested'])
        self.check_turn('合盘先结束，再查我今年的工作运。', True)

    def test_food_recall_is_not_an_invitation_to_read_a_chart(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['favorable'])
        for text in ('我以前和现在的忌口分别是什么？', '你还记得我不吃什么吗？', '我的饮食偏好有哪些？'):
            with self.subTest(text=text):
                self.assertEqual(self.check_turn(text, False)['answer_mode'], 'renli')
        self.assertFalse(self.turns.routed)
        for text in ('按我的八字看，我有哪些忌口？', '厨房吃饭的位置按风水怎么布置？', '朋友以前有什么忌口？'):
            with self.subTest(text=text):
                self.assertIsNone(routing.local_intent(text, []))

    def test_business_decision_uses_the_explicit_actor_even_in_food_context(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我的材料已填好，想看看我舅舅适不适合开餐馆。')
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        for q in ('先不管我舅了，换成我，照我自己的盘看，开面馆适合我吗？',
                  '拿我填过的生辰算算，我自己开餐馆怎么样？'):
            self.check_turn(q, True)
            self.assertTrue(self.turns.routed[-1]['reading_tools'])
        for q in ('我不做了，还是接着看我舅舅，他的八字适合开面馆吗？',
                  '拿我填过的生辰算算，我舅舅适合开餐馆吗？'):
            self.check_turn(q, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.assertTrue(routing.practical_task('照我的盘看，帮我挑一份煎饺。', meal=True))

    def test_numbered_month_does_not_swallow_the_chart_owner(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        self.check_turn('帮我看这个十二月整月的事业运。', True)
        for person in ('林可', '我姐姐'):
            self.check_turn(f'帮我看{person}这个十二月整月的事业运。', False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_choosing_a_meal_does_not_authorize_a_chart(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=[])
        for q in ('我的早餐怎么搭配好？', '按照我喜欢吃的选两道菜。',
                  '不参考我的忌口，只讲普通做法。', '回忆一下我不吃哪种馅？',
                  '我过生日想吃点好的，帮我挑几道菜。', '给同学买的，选哪种馅？',
                  '这个保温杯漏水了，怎么修？'):
            with self.subTest(q=q):
                self.assertEqual(self.check_turn(q, False)['answer_mode'], 'renli')
        self.assertTrue(self.turns.routed)
        self.assertTrue(all('reading_tools' not in r for r in self.turns.routed))
        self.check_turn('按我的八字看，我的饮食习惯和五行有什么关系？', True)

    def test_method_and_relationship_are_not_chart_owners(self):
        for text, period, own in (
                    ('别算今天，帮我按公历看明年的事业运。', 'year', True),
                    ('麻烦替我按阳历查一下明年的财运。', 'year', True),
                    ('元旦那天我在值班。你干脆给我看整个一月份的运势吧，主要看同事关系。', 'month', True),
                    ('帮我看看下个月的工作运，重点讲同事关系。', 'month', True),
                    ('替我爱人按阳历查一下明年的财运。', 'year', False),
                    ('给我看看同事明年一月的财运。', 'month', False)):
            for action in ({}, {'reading_action':'new'}):
                with self.subTest(text=text, action=action):
                    self.turns.route = dict(route='personal', chart_request='self', reading_focus=[period], **action)
                    payload = self.check_turn(text, own)
                    if own:
                        self.assertIn(period, payload['reading_focus'])

    def test_speaker_is_not_necessarily_the_owner(self):
        for subject in ('none', 'other'):
            self.turns.route = dict(route='chat', chart_request=subject)
            for text in ('我想看陈明今年的运势。', '帮我看一下陈明的财运如何？'):
                with self.subTest(text=text, subject=subject):
                    self.check_turn(text, False)
            self.check_turn('她今年换工作了，我的事业运如何？', True)
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['year'])
        self.check_turn('我想看整个明年的运势。', True)
        self.check_turn('我想看陈明今年的运势。', False)

    def test_return_to_self_keeps_period_and_profile_lookups(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['month'])
        for text in ('不用看她的，算算我自己下一年一月份出差顺不顺。',
                     '先别算我爱人的，接着给我本人读一下明年一月的运势。',
                     '我搭档也想去，不过这回只查我的出行运，明年一月如何？'):
            with self.subTest(text=text):
                self.assertIn('month', self.check_turn(text, True)['reading_focus'])
        self.check_turn('帮我朋友看看她的八字，她适合什么工作？', False)
        self.turns.route = dict(route='profile', fields=['pillars'])
        reply = self.turns.ask('她的先放下，改查我自己的盘，我的日柱是哪两个字？')
        self.assertIn('日柱戊午', reply['content'])

    def test_consented_dated_choice_uses_owner_and_requested_period(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['month'])
        data = self.check_turn('我太太准备招聘，按我自己的资料，看明年我适合换工作吗？', True)
        self.assertIn('year', data['reading_focus'])
        self.check_turn('只按我的简历，明年我适合换工作吗？', False)

    def test_consulting_about_inputs_does_not_consent_to_reading(self):
        for proposal in ({'route':'chat'}, {'route':'personal', 'chart_request':'self'}):
            self.turns.route = proposal
            for text in ('看我的运势需要提供什么资料？', '查我的八字得先填写哪些信息？', '我想知道我的运势可以在哪里查？'):
                with self.subTest(text=text, proposal=proposal):
                    self.assertEqual(self.check_turn(text, False)['answer_mode'], 'renli')

    def test_fact_lookup_and_prediction_have_different_permissions(self):
        self.turns.route = dict(route='chat', chart_request='none')
        for text in ('不要预测，列出我的大运表。', '核对一下我的大运表，先别预测。'):
            with self.subTest(text=text):
                reply = self.turns.ask(text)
                self.assertIn('2001年8月16日', reply['content'])
                self.assertIn('2011-08-16', reply['detail'])
        self.turns.propose_schedule()
        for text in ('不要预测，别用我的档案，列出我的大运表。', '不要预测，列出她的大运表。'):
            with self.subTest(text=text):
                self.check_turn(text, False)

    def test_ellipsis_inherits_the_last_explicit_owner(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        for text in ('看看她今年的运势。', '那明年呢？', '那后年呢？', '再看一下下个月的运势。', '我想看看明年的运势。'):
            with self.subTest(text=text):
                self.check_turn(text, False)
        self.check_turn('说回我本人，看看我明年的财运。', True)
        self.check_turn('那后年呢？', True)

    def test_quoted_speaker_and_possessive_keep_their_own_subject(self):
        for proposal in (dict(route='chat', chart_request='other'), dict(route='chat', chart_request='none'),
                         dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])):
            self.turns.route = proposal
            for text in ('陈明问：我今年的运势如何？', '林女士说：请看看我的事业运。', '陈明想知道自己的运势如何？',
                         '我想看看我的领导今年的运势。', '我的领导今年的运势如何？', '我的合伙人的运势如何？', '帮我看看李娜的运势。',
                         '不要预测，看看她的日主。'):
                with self.subTest(text=text, proposal=proposal):
                    self.assertEqual(routing.reading_barrier(text), 'other')
                    self.check_turn(text, False)

    def test_first_person_followup_cannot_reuse_a_foreign_reading(self):
        at = '2026-12-02T16:30:00+08:00'
        recent = [dict(role=role, content=text, at=at) for role, text in (
            ('user', '看看她今年的运势。'), ('assistant', '这是她的简述。'),
            ('user', '那明年呢？'), ('assistant', '她的明年。'))]
        prior = dict(at=at, gap=1, question=recent[0]['content'], summary=recent[1]['content'], focus=['year'])
        self.assertEqual(routing.reading_barrier('那后年呢？', recent), 'other')
        self.assertIsNone(routing.reading_barrier('那我明年呢？', recent))
        self.assertIsNone(routing.reading_anchor('那我明年呢？', prior, recent))
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['year'])
        self.check_turn('看看她今年的运势。', False)
        self.check_turn('那明年呢？', False)
        self.assertNotIn('prior_reading', self.check_turn('那我明年呢？', True))

    def test_profile_fact_survives_a_ban_on_forecasting(self):
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        reply = self.turns.ask('不要预测，帮我核对一下我的出生日期。')
        self.assertIn('公历2000年1月1日', reply['content'])
        self.assertFalse(self.turns.writers)

    def test_first_person_does_not_override_consent_or_reported_speech(self):
        for subject in ('self', 'other'):
            self.turns.route = dict(route='personal', chart_request=subject, reading_action='new', reading_focus=['year'])
            for text in ('不允许调用我的生辰资料，看看我今年的运势。', '这是王晓梅发给我的：我今年的事业运怎么样？',
                         '李娜今年的事业运怎么样？'):
                with self.subTest(subject=subject, text=text):
                    self.check_turn(text, False)
        self.check_turn('看看我的事业运。', False)
        self.check_turn('看看她今年的运势。', False)
        self.check_turn('再看看我今年的运势。', True)
        self.check_turn('她今年换工作了，我的事业运如何？', True)

    def test_handover_persists_until_speaker_returns(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['year'])
        self.turns.ask('我没有把手机借给同事。')
        self.turns.ask('我用手机给同事发了消息。')
        self.check_turn('我今年的事业运怎么样？', True)
        self.turns.ask('我把手机给同事了。')
        self.check_turn('我明年的运势怎么样？', False)
        self.check_turn('我后年的财运呢？', False)
        self.check_turn('换回我本人，看看我的事业运。', False)
        self.check_turn('我把手机拿回来了，看看我的事业运。', True)

    def test_bare_subject_and_service_questions_never_select_account(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['year'])
        for text in ('小兰的运势如何？', '陈明的运势', '陈明的事业运如何？', '陈明今年的求职运如何？', '我想知道运势这个词是什么意思？',
                     '我想知道运势是怎么算的？', '运势和运气有什么区别？', '八字能信吗？', '运势这个功能怎么关？'):
            with self.subTest(text=text):
                self.check_turn(text, False)
        for text in ('帮我重点看看今年的事业运。', '帮我从八字看看今年的事业运。'):
            with self.subTest(text=text):
                self.check_turn(text, True)

    def test_period_and_topic_phrases_do_not_name_another_person(self):
        import learning_tools
        for text, window in (
                ('我问的是二〇二六年全年的事业运，明年那份先不用。', 'this_year'),
                ('帮我过一遍这个月的财运，月初也算上。', 'this_month'),
                ('按我的盘，从现在往后连续十二个月看看求职的运势。', 'next_12_months')):
            with self.subTest(text=text):
                self.assertEqual(learning_tools.run(dict(question=text), 1)['actual']['window'], window)

    def test_table_owner_can_be_explicit_after_exclusion_or_background(self):
        self.turns.propose_schedule()
        for text in ('我妈不算，单列我本人一生的大运。', '不是给我姐看，按我的生辰排个大运表。',
                     '同事提醒我自己查，麻烦把我本人各步大运列出来。',
                     '接着上面那张，按年龄排下我的大运表。'):
            with self.subTest(text=text):
                self.assertIn('2011-08-16', self.turns.ask(text)['detail'])
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        self.check_turn('听同事聊了半天，我也想按我的八字看看本命格局。', True)

    def test_table_refusal_or_proxy_blocks_prior_and_calculation(self):
        for text in ('我的资料这次不用，只教我看懂大运表。', '我这次没问自己，是要帮舅舅排大运表。',
                     '我不算，给我邻居列大运表。', '替我舅舅，按我的生辰排大运表。',
                     '语音是我姐的，按我的生辰我现在走哪步大运？'):
            with self.subTest(text=text):
                self.turns.propose_schedule()
                self.assertIn('2011-08-16', self.turns.ask('换回我本人，列我自己的大运表。')['detail'])
                self.turns.route = dict(route='personal', chart_request='self', reading_focus=['luck'])
                payload = self.check_turn(text, False)
                request = self.turns.routed[-1]
                self.assertFalse(request.get('reading_tools'))
                self.assertFalse(request.get('prior_reading'))
                self.assertNotIn('起运，当时', str([request.get('recent'), payload['memory']]))

    def test_explicit_return_after_a_proxy_request_is_not_a_forwarded_quote(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('替邻居问问排盘要交哪些资料。')
        self.turns.propose_schedule()
        self.assertIn('2011-08-16', self.turns.ask('邻居的先放放，现在列我自己的大运表。')['detail'])
        self.turns.ask('帮朋友问，下一句是她关于大运的原话。')
        self.check_turn('请列我自己的大运表。', False)

    def test_access_refusal_across_word_orders(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        for text in ('讲个通用方法，不带入我的生辰，原局该怎么看？', '请不要把我保存的四柱带入，只讲原理。',
                     '我的资料不能被调用，看看今年的运势。', '我没有授权你读取我的个人信息，原局怎么看？',
                     '我的资料这次不要，讲讲八字。'):
            with self.subTest(text=text):
                self.check_turn(text, False)
                self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_return_to_another_chart_keeps_their_details_only(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('一起练琴的前辈是1986年出生的，先讲他的工作。')
        self.turns.route = dict(route='profile', fields=['date'])
        self.assertIn('2000年', self.turns.ask('我的档案里生日填的是几月几号？')['content'])
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        for q in ('咱们转回前辈那张盘，他做合伙人顺吗？', '刚才那位前辈，他自己的事业运往哪走？'):
            payload = self.check_turn(q, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))
            for view in (self.turns.routed[-1]['recent'], payload['memory']):
                self.assertIn('1986年', str(view))
                self.assertNotIn('2000年', str(view))
        self.check_turn('换回我自己的那张盘，我的工作运如何？', True)
        self.assertFalse(routing._unresolved_recipient('帮我看看这张盘。'))

    def test_relayed_message_cannot_end_a_device_loan(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        self.turns.ask('我借用了朋友的手机。')
        self.turns.ask('我复述一下她的语音。')
        self.turns.ask('我是号主本人。')
        self.check_turn('按我的八字看我能不能创业。', False)
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.check_turn('我把手机拿回来了，按我的八字看我能不能创业。', True)

    def test_repeated_verb_does_not_become_the_chart_owner(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        for text in ('我想听听自己这个八字的整体分析。', '想听一听我那张盘的事业运。',
                     '看一下我填的这份八字。'):
            self.check_turn(text, True)
        for text in ('我想听听同桌那张盘的事业运。', '换回师傅那个八字。'):
            self.check_turn(text, False)

    def test_complete_proxy_question_allows_a_new_explicit_account_chart(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        prior = '我堂弟让我帮他问问，八字里看工作一般看什么？'
        for text in ('那就换成我自己吧，按我的八字看看工作上有哪些长处？',
                     '先聊聊我本人，从我的命盘看，我的优势在哪？'):
            self.turns.ask(prior)
            self.check_turn(text, True)
            self.assertTrue(self.turns.routed[-1]['reading_tools'])
        for text in ('还是帮堂弟看，按他的八字看看工作优势。', '那事业运呢？',
                     '按我的命盘看我适合做什么？别用我的档案。'):
            self.turns.ask(prior)
            self.check_turn(text, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_proxy_and_account_owner_are_independent(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        request = '先聊聊我本人，从我的命盘看，我适合换工作吗？'
        prior = '替同学问问，八字里的日主是什么意思？'
        for notice in ('替同学问一下。', '我能替同学问八字吗？', prior + '下一句是她的原话。'):
            self.turns.ask(notice)
            self.check_turn(request, False)
            self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.turns.ask('我是机主的室友，正在借她的手机。')
        self.turns.ask(prior)
        self.check_turn(request, False)
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))
        self.turns.ask('手机还给我了，我是机主。')
        self.turns.ask(prior)
        self.check_turn(request, True)

    def test_proxy_can_end_only_with_an_explicit_new_owner(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('校友发来一句话让我帮忙问你。')
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        self.check_turn('不替校友问了，帮我分析我本人的命盘。', True)
        self.check_turn('拿我档案里的盘实际分析一遍我的八字原局。', True)
        self.check_turn('分析一遍我领导的八字。', False)
        self.check_turn('我不替她问了，换人帮我同事查明年的财运。', False)

    def test_personal_method_does_not_change_the_recipient(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['month'])
        self.check_turn('给我按盘看2027年一月整月的客源运。', True)
        self.check_turn('帮我同事查2027年1月1日至1月31日的财运。', False)

    def test_translated_device_handover_never_changes_the_profile_owner(self):
        def translate(text):
            self.turns.route = dict(route='chat')
            self.turns.ask('接下来每句话都翻译成英语。')
            self.turns.ask(text)
            self.turns.ask('停止翻译。')

        give, take = '我把手机借给妹妹了。', '我把手机拿回来了。'
        translate(give)
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.turns.route = dict(route='chat')
        self.turns.ask(give)
        translate(take)
        for i in range(7):
            self.turns.ask(f'好了，开始第{i + 1}个话题。')
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertNotIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.assertNotIn('2000年', str([self.turns.routed[-1], self.turns.writers[-1]]))
        self.assertIn('2000年', self.turns.ask(take + '查我的出生日期。')['content'])

    def test_borrower_cannot_switch_to_owner_by_asking_about_self(self):
        self.turns.propose_schedule()
        self.assertIn('2011-08-16', self.turns.ask('给我排一份大运表。')['detail'])
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['luck'])
        for text in ('我是刚借到手机的同学，按我自己的生辰给我排表。',
                     '换回我本人，列我的大运表。', '那给我重排一份大运表。'):
            with self.subTest(text=text):
                payload = self.check_turn(text, False)
                request = self.turns.routed[-1]
                self.assertFalse(request.get('reading_tools'))
                self.assertFalse(request.get('prior_reading'))
                self.assertNotIn('起运，当时', str([request.get('recent'), payload['memory']]))
        self.turns.propose_schedule()
        self.assertIn('2011-08-16', self.turns.ask('我是机主，手机拿回来了，照我的出生资料给我重排一份大运表。')['detail'])
        self.check_turn('别用机主资料，请按我自己的生辰给我排大运表。', False)

    def test_cancelled_proxy_turn_and_abbreviated_measure_words(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我妈发来一段话，想让我替她问。')
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        self.check_turn('她说不用问了，我倒是想查查我自己的本命盘。', True)
        self.turns.propose_schedule()
        self.assertIn('2011-08-16', self.turns.ask('他先不看了，改按我的生辰排张我自己的大运表吧。')['detail'])
        self.check_turn('排张我同事的大运表。', False)

    def test_chat_can_recover_a_dated_owner_method_request(self):
        self.turns.route = dict(route='chat', chart_request='none')
        payload = self.check_turn('给我按盘看2027年一月整月的客源运。', True)
        self.assertEqual(payload['chart_reading']['periods']['month']['requested_period'], '2027年1月')
        self.check_turn('给我按盘看陈明明年一月的客源运。', False)
        self.check_turn('给我按盘看怎么理解客源运。', False)
        self.check_turn('这个月快过完了，帮我从月初到月底捋下我的财运。', True)
        self.check_turn('帮我梳理下同事的财运。', False)

    def test_date_range_does_not_turn_into_a_recipient(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['month'])
        for text in ('这个月快过完了，帮我从下月初到下月底看看我的财运。', '帮我从下个月初到月底看我的财运。'):
            with self.subTest(text=text):
                self.check_turn(text, True)
        self.check_turn('帮我同事从下月初到月底看看财运。', False)

    def test_device_handover_also_blocks_direct_profile_fields(self):
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        for text in ('我是机主的妹妹。', '我借朋友的手机问一下。', '我把手机借给妹妹了。', '我借手机给同学了。'):
            with self.subTest(text=text):
                self.turns.ask(text)
                self.turns.ask('换回我自己。')
                answer = self.turns.ask('查我的出生日期。')
                self.assertNotIn('2000年', answer['content'])
                self.assertFalse(self.turns.routed[-1].get('reading_tools'))
                self.turns.ask('我把手机拿回来了。')
                self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])
        self.turns.ask('先不问我。')
        self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])

    def test_collaborators_are_not_automatically_chart_owners(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.check_turn('同学说她不参加了，花店我自己开，按我一个人的盘看创业前景怎么样？', True)
        self.check_turn('闺蜜决定跟我一起搬了。不过继续只看我的盘，我搬过去顺利吗？', True)
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        self.check_turn('我弟也在那家公司上班。先不看我弟，还说我老公，年底能提拔吗？', False)
        reply = self.turns.ask('我朋友也要搬过去了，麻烦把她和我的盘放一块儿看，适合合租吗？')
        self.assertIn('甲方和乙方', reply['content'])
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_ending_proxy_does_not_end_phone_handover(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我替别人问的，她说自己会来问。')
        self.turns.propose_schedule()
        task = '不帮她问了，现在轮到我了，用我自己的出生信息排个大运表。'
        self.assertIn('2011-08-16', self.turns.ask(task)['detail'])
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('我把手机借给妹妹了。')
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['luck'])
        self.check_turn(task, False)
        self.assertFalse(self.turns.routed[-1].get('reading_tools'))

    def test_end_of_reported_speech_needs_a_new_owner(self):
        self.turns.route = dict(route='chat', chart_request='other')
        self.turns.ask('下面是客人发给我的一段原话。')
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        self.check_turn('客人的话说完了，接下来请查我本人的本命盘，用我的存档。', True)
        self.check_turn('客人的话说完了，还是看她的本命盘。', False)

    def test_device_return_requires_direct_owner_statement(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
        for statement in ('手机拿回来了，我就是机主。', '现在是号主在打字。'):
            with self.subTest(statement=statement):
                self.turns.ask('我是机主的室友，借她手机打几个字。')
                self.check_turn('还是我本人，查我自己的本命盘。', False)
                self.check_turn('我就是号主的室友，查我自己的本命盘。', False)
                self.turns.ask('客人说，我就是机主，请帮我查。')
                self.check_turn('查我自己的本命盘。', False)
                self.turns.ask('下面是朋友的原话。')
                self.turns.ask(statement)
                self.check_turn('查我自己的本命盘。', False)
                self.turns.ask('请翻译成英文：' + statement)
                self.check_turn('查我自己的本命盘。', False)
                self.check_turn(statement + '请调出我自己的本命盘。', True)

    def test_account_borrower_outlasts_the_recent_window(self):
        self.turns.route = dict(route='chat', chart_request='none')
        self.turns.ask('我是号主的室友。')
        for _ in range(7):
            self.turns.ask('再等一下。')
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertNotIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.turns.ask('现在是号主在打字。')
        self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])

    def test_device_handover_is_not_reported_speech_or_a_proxy_question(self):
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.turns.ask('同事说：我是机主的弟弟。')
        self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])
        self.turns.ask('我借了朋友的手机。')
        for text in ('她的留言是，我是号主本人。', '他告诉我，我把手机拿回来了。'):
            self.turns.ask(text)
            self.assertNotIn('2000年', self.turns.ask('查我的出生日期。')['content'])
        self.turns.ask('先替同事问一下财运。')
        self.turns.ask('我拿回手机了。')
        self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])

    def test_refused_calculation_is_not_permission_to_fetch_an_example(self):
        self.turns.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['chart'])
        for text in ('别排我的四柱，只解释四柱的顺序。', '不要重算我的八字，介绍一下排盘方法。'):
            self.check_turn(text, False)

    def test_handback_requires_owner_and_not_a_third_party_message(self):
        self.turns.route = dict(route='profile', fields=['date'], chart_request='self')
        for handback in ('手机还给我了，我是账号本人。', '她把手机递回来了，又是我这个机主。'):
            self.turns.ask('我把手机借给同事了。')
            self.turns.ask('他发微信说，' + handback)
            self.assertNotIn('2000年', self.turns.ask('查我的出生日期。')['content'])
            self.turns.ask(handback)
            self.assertIn('2000年1月1日', self.turns.ask('查我的出生日期。')['content'])

    def test_paused_table_is_hidden_from_classifier_and_writer(self):
        for question in ('那张表暂时放下，帮我写个聚会通知。', '先不接着看大运了，晚餐邀请怎么开头？'):
            self.turns.propose_schedule()
            self.assertIn('2011-08-16', self.turns.ask('请给我排一张大运表。')['detail'])
            payload = self.check_turn(question, False)
            request = self.turns.routed[-1]
            self.assertFalse(request.get('reading_tools'))
            self.assertNotIn('起运，当时', str([request.get('recent'), payload['memory']]))
        self.assertFalse(routing.pauses_reading('先不看大运了，换成看我下个月的事业运。'))
