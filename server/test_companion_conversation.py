"""Synthetic multi-turn dialogue and incremental evidence regressions. No credentials."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import advisory as chat
from advisory_prompts import RENLI, PROFESSIONAL, JSON_REPLY, TEXT_REPLY
import streaming
from storage import Fault

def record(role, content, current=True):
    return {'role':role,'content':content,'is_current':current}

def upstream(parts):
    def respond(system,data,limit,on_delta):
        for part in parts:
            on_delta(part)
        return ''.join(parts)
    return respond


class AppVoiceTests(unittest.TestCase):
    def test_current_turn_correction_and_memory_reach_the_writer_once(self):
        question = '怕吵的是我妹，我喜欢热闹。'
        archive = [record('user', '我妹妹不喜欢去音乐节。', current=False),
                   record('assistant', '换个安静地方？'), record('user', '你记错了。'),
                   record('assistant', '先缓缓，先去河边散步？'),
                   record('assistant', '别的会话。', current=False)]
        modes, seen = [], []
        parts = ['我记反了。', '河边那条建议划掉。']
        with (patch.object(chat, 'model_json', return_value={'route':'chat'}) as router,
              patch.object(streaming, 'model_text', side_effect=upstream(parts)) as writer):
            result = chat.answer(question, {'archive':archive}, {'birthplace':'北京'}, None,
                                 on_delta=seen.append, on_mode=modes.append, previous_mode='tianji')
        router.assert_called_once()
        writer.assert_called_once()
        self.assertEqual((modes, seen, result), (['renli'], parts, (''.join(parts), [])))
        system, data, *_ = writer.call_args.args
        self.assertTrue(system.startswith(RENLI))
        self.assertIn('重复的铺垫词', system)
        self.assertIn('连问两轮', system)
        self.assertNotIn('河边', system)
        self.assertNotIn(chat.PERSONA, system)
        self.assertEqual(data['question'], question)
        self.assertEqual(data['memory']['archive'], archive)
        self.assertEqual(data['saved_profile'], {'birthplace':'北京'})
        self.assertEqual(data['evidence'], {})

    def test_declining_a_reading_can_still_recall_a_preference_from_a_long_archive(self):
        question = '先别看风水了，我上次说最喜欢喝什么来着？'
        prior = {'current_thread':[], 'past_excerpts':[]}
        preference = record('user', '我平时喝无糖冰美式。', current=False)
        route = {'route':'chat', 'memory_terms':['冰美式']}
        modes = []
        def lookup(query):
            self.assertIn('冰美式', query)
            return dict(prior, past_excerpts=[preference])
        with patch.object(chat, 'model_json', side_effect=[route, {'answer':'无糖冰美式。'}]) as model:
            chat.answer(question, prior, None, None, lookup=lookup, on_mode=modes.append,
                        previous_mode='tianji', ordinary=True)
        self.assertEqual(modes, ['renli'])
        self.assertEqual(model.call_args.args[1]['memory']['past_excerpts'], [preference])

    def test_unrelated_archive_cannot_change_voice_or_trigger_rewrite(self):
        archive = [record('assistant', '先走一点，先试一下？', current=False),
                   record('assistant', '几点吃饭？')]
        text = '先加一点水，再加一点盐。'
        with patch.object(chat, 'model_json', side_effect=[{'route':'chat'}, {'answer':text}]) as model:
            answer = chat.answer('汤怎么调味？', {'archive':archive}, None, None, on_mode=lambda _:None)
        self.assertEqual([call.args[2] for call in model.call_args_list], ['routing','answer'])
        self.assertEqual(model.call_args.args[0], RENLI + JSON_REPLY)
        self.assertEqual(answer, (text, []))

    def test_ongoing_translation_keeps_target_and_quoted_question(self):
        memory = {'current_thread':[record('user','接下来都翻译成英文，只要译文。'),
                                    record('assistant','Shall we go?'), record('assistant','Where to?')]}
        route = {'route':'chat', 'chart_request':'text_task', 'delivery_language':'en'}
        modes = []
        with (patch.object(chat, 'model_json', return_value=route),
              patch.object(streaming, 'model_text', side_effect=upstream(['What is my chart?'])) as writer):
            chat.answer('我的八字是什么？', memory, {'birthplace':'北京'}, None, on_delta=lambda _:None,
                        on_mode=modes.append, previous_mode='tianji')
        system, data, *_ = writer.call_args.args
        self.assertEqual(modes, ['renli'])
        self.assertIn(RENLI, system)
        self.assertIn('BCP 47）为 en', system)
        self.assertNotIn('连问两轮', system)
        self.assertNotIn('saved_profile', data)
        self.assertEqual(data['question'], '我的八字是什么？')

    def test_tianji_preserves_professional_instructions_after_companionship(self):
        with (patch.object(chat, 'model_json', return_value={'route':'theory'}),
              patch.object(streaming, 'model_text', side_effect=upstream(['日主是出生日的天干。'])) as writer):
            chat.answer('什么叫日主？', {'current_thread':[]}, None, None, on_delta=lambda _:None,
                        on_mode=self.fail, previous_mode='renli')
        system, data, *_ = writer.call_args.args
        self.assertEqual(data['route'], 'theory')
        self.assertIn(chat.PERSONA + PROFESSIONAL, system)
        self.assertIn(TEXT_REPLY, system)
        self.assertNotIn(RENLI, system)


class CompanionConversationTests(unittest.TestCase):
    def test_home_card_only_reaches_writer_for_this_users_current_card(self):
        card = dict(day='庚申', timezone='Asia/Shanghai', observed_at='2026-12-12T10:15:00+08:00',
                    score=72, suitable=['整理思路','稳步推进'], avoid=['仓促决定','重复确认'])
        memory = {'current_thread':[
            {'role':'user','content':'聊聊前一张简报','at':'2026-12-11T14:59:00Z'},
            {'role':'user','content':'我今天首页多少分？','at':'2026-12-11T15:10:00Z'}]}
        cases = [('那今天宜什么？', True, 'self', True),
                 ('翻译“我今天多少分”', True, 'text_task', False),
                 ('我朋友今天适合做什么？', True, 'other', False),
                 ('明天的运势几分？', True, 'none', False),
                 ('帮我回忆刚才说的事', False, 'none', False)]
        for question, asked, subject, expected in cases:
            with self.subTest(question=question):
                route = {'route':'chat','chart_request':subject,'asks_daily_fortune':asked}
                with (patch.object(chat, 'model_json', return_value=route) as router,
                      patch.object(streaming, 'model_text', side_effect=upstream(['合成回答'])) as writer,
                      patch.object(chat, 'analyze') as gx):
                    chat.answer(question, memory, None, None, on_delta=lambda _:None, daily_fortune=card)
                self.assertEqual(router.call_count, 1)
                self.assertEqual(writer.call_count, 1)
                gx.assert_not_called()
                self.assertEqual([r['same_card_day'] for r in router.call_args.args[1]['recent']], [False, True])
                system, payload = writer.call_args.args[:2]
                if expected:
                    self.assertEqual(payload['daily_fortune'], dict(card,scope='general'))
                    self.assertIn('页面文字', system)
                    self.assertIn('通用简报', system)
                else:
                    self.assertNotIn('daily_fortune', payload)

    def test_home_score_and_chart_question_keep_the_verified_flow(self):
        from test_gx_sync import AT, FLOW, PROFILE, WINDOW, ObservationClock, response, sample
        card = dict(day=FLOW['day'],timezone=WINDOW['timezone'],observed_at=AT,
                    score=72,suitable=['梳理思路','核对账目'],avoid=['急于求成','临时改约'])
        route={'asks_daily_fortune':True,'checks_flow_day':True,'route':'chat','reading_focus':['day']}
        with (patch.object(chat,'datetime',ObservationClock),
              patch.object(chat,'model_json',return_value=route) as router,
              patch.object(chat,'remote',return_value=response()) as gx,
              patch.object(streaming,'model_text',side_effect=upstream(['合成回答'])) as writer):
            chat.answer('首页今天打了几分，今天的流日和我的原局有哪些关系？',
                        {'archive':[]},PROFILE,sample(),observation_context=WINDOW,
                        on_delta=lambda _:None,daily_fortune=card)
        router.assert_called_once()
        gx.assert_called_once()
        writer.assert_called_once()
        payload=writer.call_args.args[1]
        self.assertEqual(payload['route'],'personal')
        self.assertEqual(payload['daily_fortune'],dict(card,scope='personal'))
        self.assertEqual(payload['chart_reading']['periods']['day']['pillar']['ganzhi'],FLOW['day'])

    def check_chat_stream(self, question, memory, parts, *, setup_requested=False, delivery_language=None):
        """Exercise the real router-to-composer path with model I/O replaced."""
        expected_memory = deepcopy(memory)
        current = ([row for row in memory['archive'] if row['is_current']]
                   if 'archive' in memory else memory.get('current_thread', []))
        expected_recent = [{'role': row['role'], 'content': row['content']} for row in current]
        visible = []

        def generate(system, data, limit, emit):
            self.assertIn('默认用中文回答用户', system)
            self.assertIn('翻译', system)
            self.assertIn('按所要求的语言', system)
            self.assertEqual(data['memory'], expected_memory)
            self.assertEqual(data['question'], question)
            self.assertEqual(data['route'], 'chat')
            self.assertEqual(data['instruction'], '')
            self.assertEqual(data.get('delivery_language'),delivery_language)
            self.assertIn(chat.PERSONA,system)
            if delivery_language:
                self.assertIn('问句译为问句，不回答它',system)
                self.assertIn('本轮目标语言（BCP 47）为 '+delivery_language,system)
            self.assertIs(data['setup_requested'], setup_requested)
            self.assertEqual(data.get('setup_path'),chat._SETUP_PATH if setup_requested else None)
            for stale_key in ('capability', 'max_sentences', 'topic_pivot', 'conversation_preference'):
                self.assertNotIn(stale_key, data)
            for index, part in enumerate(parts):
                emit(part)
                self.assertEqual(visible, parts[:index+1], '每个片段应在下一段产生前可见')
            return ''.join(parts)

        with (patch.object(chat, 'model_json', return_value={'route': 'chat', 'reading_scope': 'none','setup_requested':setup_requested,'delivery_language':delivery_language}) as router,
              patch.object(chat, 'analyze', side_effect=AssertionError('闲聊不应调用算核')),
              patch.object(chat, 'compose', wraps=chat.compose) as composer,
              patch.object(streaming, 'model_text', side_effect=generate) as model):
            answer = chat.answer(question, memory, None, None, on_delta=visible.append)
        router.assert_called_once()
        self.assertEqual(router.call_args.args[0], chat.ROUTING)
        self.assertEqual(router.call_args.args[1]['recent'], expected_recent)
        self.assertEqual(router.call_args.args[1]['question'], question)
        composer.assert_called_once()
        model.assert_called_once()
        self.assertEqual(answer, (''.join(parts), []))
        self.assertEqual(visible, parts)

    def test_ability_answer_does_not_solicit_or_teach_an_unfounded_rule(self):
        question = '你会看八字吗？'
        self.check_chat_stream(question, {'archive': []}, ['会，我能读四柱，', '也能讲有典籍依据的术语。'])
        history = {'archive': [
            record('user', '我喜欢短小品。', False),
            record('user', '我们排小品：你演不懂八字、只想赶末班车的摊主。只接台词。'),
            record('assistant', '好，你演客人。'),
        ]}
        self.check_chat_stream(question, history, ['八字我不懂，', '末班车我可不能再错过了！'])

    def test_missing_then_repeat_changes_instruction_without_rerequest(self):
        question = '我想看看我今天的喜用。'
        memory = {'archive': []}
        visible = []
        first_parts = ['你的个人喜用眼下还定不下来。', '你之前问过喜用的意思。',
                       '这里还没有可核对的命盘。', '愿意提供出生资料吗？']
        with (patch.object(chat, 'model_json', side_effect=AssertionError('首轮直接个人结果无需路由')),
              patch.object(streaming, 'model_text', side_effect=upstream(first_parts)) as model):
            first, _ = chat.answer(question, memory, None, None, on_delta=visible.append)
        data = model.call_args.args[1]
        self.assertEqual(data['memory'], memory)
        self.assertFalse(data['same_limit_discussed'])
        self.assertEqual(first, '你的个人喜用眼下还定不下来。这里还没有可核对的命盘。')
        self.assertEqual(first, ''.join(visible))

        memory = {'archive': [record('user', '其他对话中的信息也要保留。', False),
                              record('user', question), record('assistant', first)]}
        visible = []
        follow = '那此刻的喜用呢？'
        with (patch.object(chat, 'model_json', return_value={'route': 'personal', 'reading_scope': 'current'}) as router,
              patch.object(streaming, 'model_text', side_effect=upstream(
                  ['换成此刻，也还不能定。', '前面已经说过。', '你还缺四柱资料。'])) as model):
            text, citations = chat.answer(follow, memory, None, None, on_delta=visible.append)
        router.assert_called_once()
        self.assertEqual(router.call_args.args[0], chat.ROUTING)
        self.assertEqual(router.call_args.args[1]['recent'][-1]['content'], first)
        data = model.call_args.args[1]
        self.assertTrue(data['brief_repeat'])
        self.assertTrue(data['same_limit_discussed'])
        self.assertEqual(data['reading_scope'], 'current')
        self.assertEqual(data['max_sentences'], 1)
        self.assertEqual(data['memory'], memory)
        self.assertEqual((text, citations), ('换成此刻，也还不能定。', []))
        self.assertEqual(visible, [text])

    def test_acknowledgement_resumes_two_personal_turns_even_without_old_template(self):
        q='我想看看我今天的喜用。'
        memory={'archive':[record('user',q),record('assistant','眼下我算不出今天你具体喜哪一行。')]}
        with patch.object(chat,'model_json',return_value={'answer':'你的生辰已存好，还没有对应的排盘。','source_ids':[]}) as model:
            text,_=chat.answer('我刚把资料填好了',memory,{'hour_known':True},None)
        data=model.call_args.args[1]
        self.assertEqual(data['resuming_question'],q);self.assertEqual(data['question'],'我刚把资料填好了')
        self.assertTrue(data['profile_saved']);self.assertIn('已存好',text)

    def test_partial_profile_carries_known_pillars_and_caveats_missing_hour(self):
        p={'hour_known':False,'pillars':{'year':'丙子','month':'辛卯','day':'甲子'}}
        out=[]
        with patch.object(streaming,'model_text',side_effect=upstream(['目前可以读到年柱丙子、月柱辛卯和日柱甲子。','你的喜用神是金。'])) as model:
            text,cites=chat.answer('我的喜用是什么？',{},p,None,on_delta=out.append)
        self.assertEqual(model.call_args.args[1]['known_pillars'],p['pillars'])
        self.assertEqual(''.join(out),text);self.assertIn('时辰未知',text);self.assertNotIn('喜用神是金',text);self.assertFalse(cites)

    def test_decline_then_change_topic_preserves_current_and_old_memory(self):
        memory = {'archive': [record('user', '我的面试是周五。', False),
                              record('user', '我不想填出生资料。'), record('assistant', '好。')]}
        self.check_chat_stream('换个话题吧，我最近工作压力好大。', memory, ['你提到周五有面试，', '这几天过得怎么样？'])

    def test_decline_then_ask_for_setup_in_chat(self):
        history = {'current_thread': [record('user', '我不想填出生资料。'), record('assistant', '好。')],
                   'past_excerpts': [record('user', '以前用过这个应用。', False)]}
        self.check_chat_stream('我改主意了，入口在哪？', history, ['右上角设置图标 → ', '生辰资料。'], setup_requested=True)

    def test_decline_then_explicitly_request_setup_for_personal_reading(self):
        setup = '右上角设置图标 → 生辰资料'
        refusal = [record('user', '我不想填出生资料。'), record('assistant', '好。')]
        previous_reading = [record('user', '我今天的喜用是什么？'),
                            record('assistant', '还没有可核对的命盘，今天的喜用无法确定。')]
        for preface, mock_parts in [
            ([], ['可以去右上角设置图标 → ', '生辰资料。']),
            (previous_reading, ['目前还不能确定个人喜用。', '点右上角设置图标 → ', '生辰资料。']),
        ]:
            with self.subTest(had_previous_reading=bool(preface)):
                memory = {'archive': preface + refusal}
                question = '我改主意了，怎么填生辰看我的喜用？'
                visible = []
                unsolicited = '请提供你的生辰资料。'
                mock_parts = ['请提供你的', '生辰资料。', *mock_parts]
                with (patch.object(chat, 'model_json', return_value={'route': 'personal', 'reading_scope': 'natal', 'setup_requested': True}) as router,
                      patch.object(streaming, 'model_text', side_effect=upstream(mock_parts)) as model):
                    text, citations = chat.answer(question, memory, None, None, on_delta=visible.append)
                router.assert_called_once()
                self.assertEqual(router.call_args.args[0], chat.ROUTING)
                data = model.call_args.args[1]
                self.assertEqual(data['chart_limit'], 'missing_profile')
                self.assertTrue(data['allow_setup_help'])
                self.assertIn(setup, data['instruction'])
                self.assertEqual(data['memory'], memory)
                self.assertIn(setup, text)
                self.assertNotIn(unsolicited, text)
                self.assertNotIn(unsolicited, ''.join(visible))
                self.assertEqual(''.join(visible), text)
                self.assertFalse(citations)

    def test_same_turn_change_of_mind_uses_router_decision_with_or_without_history(self):
        history=[record('user','刚刚问的是我今天的喜用。'),record('assistant','此刻无法判断。')]
        cases=[
            ('我本来没想填，想看我今天的喜用，还是告诉我该从哪一页录入吧。',True),
            ('我今天的喜用呢？生辰我原本不想说，不过我现在愿意自己去填，点哪儿？',True),
            ('想看我的喜用，本来想问入口，算了，今天还是不填，也别提怎么操作。',False),
            ('我想看我的喜用，但是不想填资料，别告诉我在哪填。',False),
            ('我的喜用现在能判断吗？我愿意填资料。',False),
            ('朋友问“从哪儿点进去填写”，我本人只想知道此刻的喜用。',False),
        ]
        path='右上角设置图标 → 生辰资料'
        for current in ([],history):
            for question,decision in cases:
                with self.subTest(question=question,has_history=bool(current)):
                    memory={'archive':current}
                    visible=[]
                    routing={'route':'personal','reading_scope':'current','setup_requested':decision}
                    parts=['当前还定不下你的个人喜用。','请把生日告诉我。','可以去右上角设置图标 → 生辰资料。']
                    with (patch.object(chat,'model_json',return_value=routing) as router,
                          patch.object(streaming,'model_text',side_effect=upstream(parts)) as generator):
                        text,citations=chat.answer(question,memory,None,None,on_delta=visible.append)
                    router.assert_called_once()
                    self.assertEqual(router.call_args.args[0],chat.ROUTING)
                    self.assertEqual(router.call_args.args[1]['question'],question)
                    data=generator.call_args.args[1]
                    self.assertIs(data['allow_setup_help'],decision)
                    self.assertEqual(data['memory'],memory)
                    self.assertEqual(path in text,decision)
                    self.assertNotIn('生日告诉我',text)
                    self.assertEqual(data['max_sentences'],1 if current and not decision else 2)
                    self.assertEqual((text,citations),(''.join(visible),[]))

    def test_quoted_or_translated_setup_question_with_no_history_uses_chat_route(self):
        self.check_chat_stream('请翻译成英文：“我今天的喜用呢？本来不想填，那现在该去哪录入？”',{},
                               ['What are my favorable elements today? ', 'Where do I enter my details?'],delivery_language='en')
        self.check_chat_stream('我的台词是“我今天的喜用呢？告诉我入口在哪。”你只接下一句。',{},
                               ['慢着，', '我只管给你卖票。'])

    def test_unconfirmed_setup_field_never_enables_directions(self):
        question='我今天的喜用现在可以确定吗？我知道设置在哪。'
        path='右上角设置图标 → 生辰资料'
        for value in (None,'true',1):
            with self.subTest(value=value):
                routing={'route':'personal','reading_scope':'current'}
                if value is not None:
                    routing['setup_requested']=value
                with (patch.object(chat,'model_json',return_value=routing) as router,
                      patch.object(streaming,'model_text',side_effect=upstream(['尚不能确定。','可以去'+path+'。'])) as model):
                    text,_=chat.answer(question,{},None,None,on_delta=lambda _part:None)
                router.assert_called_once()
                self.assertFalse(model.call_args.args[1]['allow_setup_help'])
                self.assertNotIn(path,text)

    def test_empty_profile_cannot_claim_known_pillars_or_missing_specific_hour(self):
        out=[]
        with patch.object(streaming,'model_text',side_effect=upstream(['出生时辰未知，只能就已有的三柱聊。','今天这个时点，我还定不了你个人的喜用。'])) as gen:
            text,_=chat.answer('我想看看我今天的喜用',{},None,None,on_delta=out.append)
        data=gen.call_args.args[1]
        self.assertEqual(data['chart_limit'],'missing_profile')
        self.assertNotIn('known_pillars',data);self.assertNotIn('三柱',data['instruction'])
        self.assertNotIn('时辰',text);self.assertNotIn('三柱',text);self.assertEqual(text,''.join(out))

    def test_listening_request_never_invokes_reading_or_planning(self):
        memory = {'archive': [record('user', '有工作没做完，关电脑都觉得心虚。')]}
        self.check_chat_stream('陪我说两句。', memory, ['电脑是关了，', '心思还留在那件没做完的事上。'])

    def test_subtitles_keep_the_requested_language_and_stream_without_chat_overrides(self):
        subtitles = [
            ('英文', [
                ('陪我说两句。', ['Talk to me ', 'for a bit.']),
                ('你不想说生辰也没关系。', ["It’s okay if you don’t want to share ", 'when you were born.']),
                ('我今天的喜用是什么？', ['What are my favorable ', 'elements today?']),
            ]),
            ('日文', [
                ('陪我说两句。', ['少しだけ、', '話し相手になって。']),
                ('你不想说生辰也没关系。', ['生年月日を言いたくなければ、', 'それでもいいよ。']),
                ('我今天的喜用是什么？', ['今日の私にとって、', 'どの五行がよいの？']),
            ]),
        ]
        for language, cases in subtitles:
            memory = {'archive': [record('user', '我的面试在周五。', False),
                                  record('user', f'下面都是字幕台词，请直接翻译成{language}。'),
                                  record('assistant', '好。')]}
            for original, translated in cases:
                with self.subTest(language=language, original=original):
                    self.check_chat_stream(original, memory, translated,delivery_language={'英文':'en','日文':'ja'}[language])

    def test_subtitle_speaker_changes_their_mind_until_user_explicitly_exits(self):
        memory={'archive':[record('user','我在做英文字幕。从现在起每句中文都是对白，只给我英文译文。'),
                           record('assistant','好，你发对白。')]}
        original='我之前不想填资料，现在改主意了，怎么填？'
        translation=['I didn’t want to fill it in before, ', 'but I’ve changed my mind. How do I do it?']
        self.check_chat_stream(original,memory,translation,delivery_language='en')
        memory['archive'] += [record('user',original), record('assistant',''.join(translation))]
        self.check_chat_stream('不用翻译了，我现在问的是App入口。',memory,
                               ['点右上角设置图标，', '进入「生辰资料」。'],setup_requested=True)

    def test_nonstream_json_keeps_default_chinese_and_explicit_language_choice(self):
        memory = {'archive': [record('user', '把我接下来这句翻成英文，只要译文。')]}
        with patch.object(chat, 'model_json', side_effect=[
            {'route': 'chat', 'reading_scope': 'none','delivery_language':'en'}, {'answer': 'Stay a little.', 'source_ids': []}
        ]) as model:
            reply = chat.answer('陪我说两句。', memory, None, None)
        self.assertEqual(reply, ('Stay a little.', []))
        self.assertEqual(model.call_count, 2)
        system, data, _ = model.call_args.args
        self.assertIn('默认用中文回答用户', system)
        self.assertIn('按所要求的语言', system)
        self.assertIn('本轮目标语言（BCP 47）为 en',system)
        self.assertEqual(data['memory'], memory)

    def test_unusable_delivery_language_keeps_default_generation(self):
        for language in ('und','mul','ja\n额外要求','EN US',False):
            with self.subTest(language=language), patch.object(chat,'model_json',return_value={
                    'route':'chat','delivery_language':language}),patch.object(streaming,'model_text',
                    side_effect=upstream(['在呢。'])) as model:
                text,_=chat.answer('你在吗？',{},None,None,on_delta=lambda _part:None)
                self.assertEqual(text,'在呢。')
                self.assertNotIn('delivery_language',model.call_args.args[1])
                self.assertIn(chat.PERSONA,model.call_args.args[0])

    def test_general_definition_without_a_chapter_is_substantive(self):
        out=[]
        with (patch.object(chat,'model_json',return_value={'route':'theory','ids':[]}),
              patch.object(chat.classics_search,'retrieve',return_value={}),
              patch.object(streaming,'model_text',side_effect=upstream(['日主是','日柱的天干。'])) as generator):
            text,cites=chat.answer('什么是日主？',{},None,None,on_delta=out.append)
        self.assertEqual(text,'日主是日柱的天干。');self.assertEqual(''.join(out),text);self.assertFalse(cites)
        self.assertTrue(generator.call_args.args[1]['native']['definitions'])

    def test_citations_can_split_header_and_hidden_blank_lines(self):
        chosen='C-XIN-SUMMER-JI'; unused='C-XIN-WINTER-DING';out=[]
        with patch.object(chat,'model_json',return_value={'route':'theory','ids':[chosen,unused]}),patch.object(streaming,'model_text',side_effect=upstream(['["C-XIN-', 'SUMMER-JI"]\n\n', '  条件是夏火多。','不能单凭季节来断。'])) as model:
            text,cites=chat.answer('辛金生在夏天就一定喜己土吗？',{},None,None,on_delta=out.append)
        self.assertIn('展示给用户的中文正文', model.call_args.args[0])
        self.assertEqual(text,''.join(out));self.assertEqual(len(out),2);self.assertEqual(cites,[{'book':chat.BOOKS[chosen]['book'],'chapter':chat.BOOKS[chosen]['chapter']}]);self.assertNotIn('SUMMER',text)

    def test_unknown_citation_aborts_before_any_claim_is_visible(self):
        out=[]
        with patch.object(chat,'model_json',return_value={'route':'theory','ids':['C-XIN-SUMMER-JI']}),patch.object(streaming,'model_text',side_effect=upstream(['["unknown"]\n错误的内容'])):
            with self.assertRaises(Fault):
                chat.answer('辛金生在夏天就一定喜己土吗？',{},None,None,on_delta=out.append)
        self.assertFalse(out)

    def test_retrieved_quote_survives_split_tokens_and_only_its_chapter_is_public(self):
        question = '那身弱的情况呢？'
        history = {'archive':[record('user','刚才说的印多用财要看什么？'),record('assistant','要看它起了什么作用。')]}
        # Synthetic candidates verify source binding without checking in any transcription.
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'甲例有前提。乙例须另看。','scope':'编辑概述'},
                   'b':{'book':'乙书','chapter':'乙篇','quote':'另有一说。','scope':'另一种条件'}}
        for streaming_request in (True,False):
            with self.subTest(streaming=streaming_request):
                route = {'route':'theory','knowledge_terms':['印多用财','身弱']}
                visible = []
                if streaming_request:
                    json_replies = [route]
                else:
                    json_replies = [route, {'answer':'原文说〖引2〗。条件不同。','source_ids':['a']}]
                with (patch.object(chat.classics_search,'retrieve',return_value=sources) as search,
                      patch.object(chat,'model_json',side_effect=json_replies),
                      patch.object(streaming,'model_text',side_effect=upstream(
                          ['["a"]\n原文说','〖','引2','〗。条件不同。']))):
                    text, cites = chat.answer(question,history,None,None,on_delta=visible.append if streaming_request else None)
                search.assert_called_once_with(question,terms=['印多用财','身弱'],preferred_ids=[])
                self.assertEqual(text,'原文说“乙例须另看”。条件不同。')
                self.assertEqual(cites,[{'book':'甲书','chapter':'甲篇'}])
                if streaming_request:
                    self.assertEqual(text,''.join(visible))
                    self.assertNotIn('引2',str(visible))

    def test_unselected_or_invented_quote_cannot_reach_the_stream(self):
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'甲例用字。','scope':'其意是甲。'},
                   'b':{'book':'乙书','chapter':'乙篇','quote':'乙例用字。'}}
        data = {'question':'出处呢？','evidence':sources,'route':'theory','native':{}}
        for invalid in ('〖引2〗','“杜撰的文字”','“其意是甲”'):
            with self.subTest(quote=invalid), patch.object(streaming,'model_text',
                    side_effect=upstream(['["a"]\n书中说：', invalid[:-1],invalid[-1]])):
                out = []
                text,citations = chat.compose(data,sources,out.append)
                self.assertEqual(''.join(out),chat.CitedProse.missing)
                self.assertEqual(text,''.join(out))
                self.assertNotIn(invalid,text)
                self.assertEqual(citations,[])

    def test_invalid_attribution_cannot_cancel_valid_explanation_in_the_same_stream(self):
        data = {'question':'比较两种取法？','route':'theory','native':{}}
        sources = {'a':{'book':'甲书','chapter':'甲篇','quote':'合看两项。'}}
        parts = ['["a"]\n这段说的是不同层次。原文说：','“伪造的文字”。',
                 '第一步是〖引1〗。接下来要看两项怎样配合。']
        with patch.object(streaming,'model_text',side_effect=upstream(parts)):
            out = []
            text,citations = chat.compose(data,sources,out.append)
        self.assertEqual(text,''.join(out))
        self.assertNotIn('伪造',text)
        self.assertIn('合看两项',text)
        self.assertIn('怎样配合',text)
        self.assertEqual(citations,[{'book':'甲书','chapter':'甲篇'}])

    def test_retry_invalid_first_line_with_short_turn_local_source_keys(self):
        source = {'book':'测试书','chapter':'冬篇','quote':'据节令而辨。'}
        sources = {'gx-long-private-record-0123456789':source}
        received = []
        def model(system, data, limit, publish):
            self.assertEqual(data['evidence'], {'S1':source})
            self.assertIn('S1',system)
            received.append(True)
            if len(received) == 1:
                publish('["另一本"]\n不能发给用户。')
            else:
                publish('["S1"]\n这里须〖引1〗。')
        with patch.object(streaming,'model_text',side_effect=model):
            chunks = []
            text, citations = chat.compose({'route':'personal','question':'出自哪章？'}, sources, chunks.append)
        self.assertEqual(len(received),2)
        self.assertEqual(text,''.join(chunks))
        self.assertIn('据节令而辨',text)
        self.assertNotIn('不能发给用户',text)
        self.assertEqual(citations,[{'book':'测试书','chapter':'冬篇'}])

    def test_exact_quotation_miss_never_uses_nearby_or_catalog_citations(self):
        question = '《甲书》里真的有‘有西瓜格者必在星期三发财’这句吗？请给原句和篇章。'
        with (patch.object(chat,'model_json',return_value={'route':'theory','ids':[chat.CLASSICS[0]['id']]}) as model,
              patch.object(chat.classics_search,'retrieve',side_effect=AssertionError('exact check only')),
              patch.object(chat.classics_search,'exact_matches',return_value={}) as verify):
            out = []
            text,citations = chat.answer(question,{},None,None,on_delta=out.append)
        verify.assert_called_once_with('有西瓜格者必在星期三发财',question)
        self.assertEqual(text,''.join(out))
        self.assertIn('没查到',text)
        self.assertIn('《甲书》',text)
        self.assertEqual(citations,[])
        model.assert_called_once()

    def test_search_miss_never_restores_another_books_selected_catalog_id(self):
        question = '《从未入库的甲书》谈调候的条件有哪些？'
        for available in (True,False):
            with self.subTest(index_available=available), patch.object(chat.classics_search,'database_available',return_value=available), patch.object(
                    chat.classics_search,'retrieve',return_value={}), patch.object(chat,'model_json',side_effect=[
                       {'route':'theory','ids':[chat.CLASSICS[0]['id']]},{'answer':'这本书的篇章还没有核对到。','source_ids':[]}
                    ]) as model:
                _,citations = chat.answer(question,{},None,None)
                self.assertEqual(model.call_args.args[1]['evidence'],{})
                self.assertFalse(citations)

    def test_term_in_quotes_does_not_require_a_classical_attribution(self):
        data = {'question':'日主是什么意思？','route':'theory','native':{'definitions':[chat._TERMS['日主']]}}
        with patch.object(streaming,'model_text',side_effect=upstream(['这里的“日','主”是日柱的天干。'])):
            out = []
            text,citations = chat.compose(data,{},out.append)
        self.assertEqual(text,''.join(out))
        self.assertFalse(citations)
        self.assertIn('日主',text)

    def test_unsourced_specific_question_reaches_composer_without_fake_reference(self):
        question = '有没有一本古书记载这个冷僻说法？'
        with (patch.object(chat.classics_search,'retrieve',return_value={}),
              patch.object(chat,'model_json',side_effect=[
                  {'route':'theory','ids':[]},{'answer':'你问的这句话，目前还找不到能核实的篇章。','source_ids':[]}
              ]) as model):
            text, cites = chat.answer(question,{},None,None)
        self.assertIn(chat.PROFESSIONAL,model.call_args.args[0])
        self.assertEqual(model.call_args.args[1]['evidence'],{})
        self.assertTrue(text)
        self.assertEqual(cites,[])

    def test_complete_chart_without_conclusion_never_exposes_raw_diagnostics(self):
        for text in ('全链规则未接合','五层中出现内部编号ABC','分支ID-P9 尚未载入'):
            answer=chat.reading_text({'status':'out_of_scope','explanation':text})
            self.assertNotIn(text,answer);self.assertNotIn('填写',answer);self.assertIn('无法确定',answer)

if __name__=='__main__':
    unittest.main()
