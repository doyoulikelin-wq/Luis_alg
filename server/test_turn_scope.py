"""Source boundaries at the authenticated App entry. Local SQLite and stubbed writer only."""
import json
import unittest
from unittest.mock import patch

import advisory
import impressions
import memory_events
import storage
import test_feng_shui
import test_shape_chat
import turn_router


class TurnScopeTests(unittest.TestCase):
    def test_scope_is_a_source_instruction_not_a_mention_or_quoted_material(self):
        for request in ('只根据本条消息的材料判断。', '仅依据我这次给出的信息。', '只看这段文字，帮我改写。',
                        '不要翻以前的聊天记录，我的档案也别查。', '请勿调取历史记录和个人资料。', '不读个人档案或记忆。',
                        '先前讲到的经历和我的档案都不用查。', '别用我上次讲过的情况，也别看我的盘。',
                        '仅用这条消息，我想知道明天哪个时间合适。', '只用我刚发的这段文字。'):
            self.assertTrue(memory_events.current_turn_only(request), request)
        for request in ('帮我查档案。', '只看本次会话，延续上一轮。', '请根据我的档案，不要提及生日。',
                        '回复里不要提我的档案。', '翻译“只用本条消息，不要查看历史”。', '范围仅限本次会话。',
                        '不要只看这条消息，也看看上文。', '接着刚才的建议继续。', '我只想问我的档案。',
                        '别查档案，翻译我上句的话。', '别用旧记录，请按设置里的本人命盘看。'):
            self.assertFalse(memory_events.current_turn_only(request), request)

    def test_restricted_turn_skips_archive_and_tools_and_does_not_erase_the_thread(self):
        app = test_feng_shui.FengShuiTests()
        self.addCleanup(app.doCleanups)
        app.setUp()
        profile = json.dumps(test_shape_chat.PROFILE)
        with app.db as con:
            con.execute("UPDATE accounts SET profile=? WHERE id='a'", (profile,))
            con.execute("INSERT INTO messages VALUES('old','c','x','user','之前选过青松场。','[]','2026-02-01T00:00:00Z')")
            con.execute("INSERT INTO messages VALUES('old-a','c','x','assistant','旧建议是青松场。','[]','2026-02-01T00:00:01Z')")
        requests = []
        def model(system, data, kind):
            requests.append((kind, data))
            if kind == 'routing':
                return {'route':'chat'}
            return {'answer':'上午十点更适合。'}
        self.enterContext(patch.object(advisory, 'model_json', side_effect=model))
        with self.subTest(step='restricted'):
            from contextlib import ExitStack
            with ExitStack() as blocked:
                for module, name in ((storage,'memory'), (storage,'recent_answers'), (storage,'speaker_history'),
                                     (impressions,'context'), (memory_events,'Recall'), (turn_router,'select'),
                                     (advisory.reading_tools, 'lookup')):
                    blocked.enter_context(patch.object(module, name, side_effect=AssertionError(name)))
                question = '仅根据本条消息回答，明天可以选十点和下午两点，上午精力好，帮我选个时间。'
                response = app.send(question, 'scoped', analysis_input={'pillars':test_shape_chat.PROFILE['pillars']},
                                    shape_context=test_shape_chat.ANNUAL, profile_revision=test_shape_chat.REVISION)
                self.assertEqual(response['message']['content'], '上午十点更适合。')
                self.assertEqual(response['message']['answer_mode'], 'renli')
                self.assertEqual([kind for kind, _ in requests], ['answer'])
                data = requests[0][1]
                self.assertEqual(data['memory'], {'current_thread': []})
                self.assertEqual(data['question'], question)
                self.assertFalse(data['profile_saved'])
                self.assertNotRegex(str(data), '青松场|己卯|saved_profile|chart_reading|companion_preferences')
                self.assertNotIn('己卯', app.db.execute('SELECT chart_json FROM chat_attempts').fetchone()[0])
        requests.clear()
        app.send('还记得我之前选过哪一场吗？', 'normal')
        self.assertIn('青松场', str(requests))
        self.assertEqual(app.db.execute('SELECT profile FROM accounts').fetchone()[0], profile)
        self.assertEqual(app.db.execute("SELECT count(*) FROM messages WHERE conversation='c'").fetchone()[0], 6)
