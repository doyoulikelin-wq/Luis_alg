"""Synthetic evidence and real chat writer boundaries. No live provider or account."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import advisory
import impression_insight as insight
from impression_questions import BANK
import impressions
import server
import storage as db


def row(text, key='one', thread='a', mode='renli'):
    return dict(text=text, id=key, thread=thread, mode=mode)


class InsightTests(unittest.TestCase):
    def test_only_own_renli_words(self):
        for text in ('我不喜欢画画。', '我喜欢的那个人喜欢独处。', '替朋友问，我想去河边走走。',
                     '他问我喜欢什么。', '我想请教你我喜欢的人适合独处吗？', '翻译成英文：我喜欢画画。',
                     '我希望他能按时下班。', '我想让女儿学画画。', '我想给妹妹买一套画笔。', '我想学画画，别再问我这件事。',
                     '如果我喜欢独处，你怎么看？', '我说过了，别记这句，我喜欢独处。'):
            with self.subTest(text):
                self.assertIsNone(insight.candidate([row(text)], set()))
        text = '想去河边坐坐。其实去哪儿都行，就想自己待会儿。'
        self.assertIsNone(insight.candidate([row(text, mode='tianji')], set()))
        self.assertIsNone(insight.candidate([row(text)], {'one'}))
        note = insight.candidate([row(text)], set())
        self.assertTrue(insight.is_generated(note['text']))
        self.assertFalse(insight.is_generated('我只想画画。'))
        self.assertEqual(note['source'], text)
        self.assertIn('安静', note['text'])
        self.assertEqual(insight.candidate([row('想去河边坐坐，自己待一会儿。')], set())['text'], note['text'])
        for example, term in (('约朋友好好吃顿饭，好久没见了。', '朋友'),
                              ('把画到一半的那幅画拿出来。', '画'), ('我喜欢烤面包。', '烤面包')):
            self.assertIn(term, insight.candidate([row(example)], set())['text'])

    def test_translation_scoped_to_thread(self):
        history = [row('从现在起，每句话翻译成英语'), row('我想去河边散步。', 'two')]
        self.assertIsNone(insight.candidate(history, set()))
        history.append(row('我喜欢画画。', 'three', 'b'))
        self.assertEqual(insight.candidate(history, set())['id'], 'three')

    def test_only_explicit_presets_invite_a_followup(self):
        note = dict(text='我改过的私事', confirmed=True)
        self.assertNotIn('私事', insight.greeting(note))
        for answer, kind in zip(BANK['followup']['choices'] + ['不用主动问我'], [None, 'resume', 'ask', None]):
            self.assertEqual(insight.welcome(note, [dict(id='followup', answer=answer)]), kind)

    def test_no_unconfirmed_or_expired_details(self):
        state = dict(impression=dict(text='猜测', confirmed=False),
                     answers=[dict(id='home', day='2026-01-01', text='今天推开家门', answer='暖灯')])
        self.assertEqual(insight.for_reply(state, '2026-01-02'), {})
        self.assertIn('暖灯', str(insight.for_reply(state, '2026-01-01')))

    def test_never_read_for_translation_greetings_or_professional_writer(self):
        lookup = Mock()
        with patch.object(advisory, 'compose', return_value=('好', [])):
            for question, renli, task, route in (('你好', True, False, {}), ('翻译', True, True, {}),
                                                  ('朋友的情况', True, False, {'chart_request':'other'}),
                                                  ('帮我看八字', False, False, {})):
                advisory._chat_answer(question, {}, None, {}, route, (), task, None, None,
                                      renli=renli, companion=lookup)
        lookup.assert_not_called()

    def test_confirm_change_and_forget_reach_real_chat_path(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DB', Path(directory) / 'chat.sqlite3'))
        db.initialize()
        con = self.enterContext(closing(db.conn()))
        with con:
            for user in ('a', 'b'):
                con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)', (user,user,'unused'))
                con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",
                            (user,user))
                con.execute('INSERT INTO sessions VALUES(?,?,?)', (db.token_hash(user),user,4102444800))
                con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)', (user,user,'测试',db.stamp(),db.stamp()))

        def turn(question='今天好累。', user='a'):
            def respond(system, data, kind):
                return {'route':'chat'} if kind == 'routing' else {'answer':'慢慢说。'}
            with patch.object(advisory, 'model_json', side_effect=respond) as model:
                server.save_turn(con, user, user, user, dict(client_id=str(uuid.uuid4()), content=question))
            self.assertIn([call.args[2] for call in model.call_args_list], (['routing', 'answer'], ['answer']))
            for call in model.call_args_list[:-1]:
                self.assertNotIn('companion_preferences', call.args[1])
            self.assertNotIn('先听我说到最后', model.call_args.args[0])
            return model.call_args.args[1].get('companion_preferences')

        def act(action, **kwargs):
            return impressions.route(con, 'a', 'POST', '', dict(offset=480, action=action, **kwargs))

        self.assertIsNone(turn('我想自己待一会儿。'))
        page = act('open')
        day = page['day']
        note = page['impression']['id']
        self.assertIsNone(turn())
        act('confirm', day=day, id=note)
        self.assertIn('安静', turn()['confirmed'])
        act('edit', day=day, id=note, text='其实我在等朋友')
        self.assertEqual(page['question']['id'], 'company')
        act('answer', day=day, id='company', answer='先听我说到最后')
        data = turn()
        self.assertEqual(data['confirmed'], '其实我在等朋友')
        self.assertEqual(data['answers'][0]['answer'], '先听我说到最后')
        self.assertIsNone(turn(user='b'))
        act('answer', day=day, id='company', answer='帮我一起想个办法')
        self.assertNotIn('先听我说到最后', str(turn()))
        act('forget', day=day, id='company')
        act('dismiss', day=day, id=note)
        self.assertIsNone(turn())
