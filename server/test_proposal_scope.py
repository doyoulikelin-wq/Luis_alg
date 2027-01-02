"""Offline App replays with a deliberately incompatible model operation."""
import unittest
from unittest.mock import patch

import advisory
import advisory_routing as routing


PROFILE = dict(year=1994, month=3, day=4, calendar='solar', birthplace='合成市',
               pillars=dict(year='甲戌', month='丙寅', day='己丑'))
PROPOSALS = (
    dict(route='profile', chart_request='self', fields=['all', 'username']),
    dict(route='personal', chart_request='self', reading_action='new', reading_focus=['day']),
    dict(route='personal', chart_request='self', reading_action='schedule', reading_focus=['luck']),
    dict(route='chat', chart_request='self', asks_daily_fortune=True),
)


class ProposalScopeTests(unittest.TestCase):
    def denied(self, text, *, writing=False):
        history = [dict(role='user', content='我的出生地是哪里？'),
                   dict(role='assistant', content='你保存的出生地是合成市。')]
        for proposal in PROPOSALS:
            with self.subTest(text=text, proposal=proposal), \
                    patch.object(advisory, 'model_json', return_value=proposal) as router, \
                    patch.object(advisory, 'compose', return_value=('日常回答', [])) as writer, \
                    patch.object(advisory.reading_tools, 'lookup', side_effect=AssertionError('unexpected lookup')), \
                    patch.object(advisory, 'profile_answer', side_effect=AssertionError('unexpected profile')):
                modes, state = [], {}
                result, _ = advisory.answer(text, {'current_thread': history}, PROFILE, None,
                    username='合成帐号', on_mode=modes.append, on_reading=lambda **kw: None, reading_state=state)
                self.assertEqual(result, '日常回答')
                self.assertEqual(modes[-1], 'renli')
                self.assertNotIn('current', state)
                self.assertNotIn('reading_tools', router.call_args.args[1])
                data = writer.call_args.args[0]
                self.assertEqual(data['question'], text)
                self.assertEqual(data['route'], 'chat')
                self.assertNotIn('合成市', str(data))
                self.assertFalse(data['profile_saved'])
                self.assertFalse({'saved_profile', 'chart_reading', 'prior_reading'} & data.keys())
                if writing:
                    self.assertTrue(data['text_task'])

    def test_relay_does_not_adopt_embedded_first_person(self):
        for text in ('同桌发来一句“查一下我的出生地”', '转来学员发来的问题，我的生日是哪天？',
                     '客人问我出生在哪？', '朋友想知道我档案里写的生日。', '小金想问问，我的八字如何？', '采访对象写道：可以按我生日把大运列成表吗？'):
            self.denied(text)

    def test_edit_preserves_material_without_profile_or_routing_fields(self):
        for text in ('帮我改下标点：我的日主是什么', '请将“我的财运怎么样”缩短到六字。',
                     '把我的命盘这个标题换个说法。'):
            self.denied(text, writing=True)

    def test_ordinary_tasks_do_not_inherit_reading(self):
        for text in ('明天要出门，带伞吗？', '周日早上八点到下午四点几个小时？',
                     '生日蛋糕选几寸？', '查我舅生日。', '我弟的生日是几号？', '档案别查，告诉我生日在哪看。'):
            self.denied(text)

    def test_reading_and_explicit_return_to_account(self):
        for text in ('同学说“我明年财运好”，帮我核对自己的八字。', '这阵子手气怎么样？', '按八字看去南方发展合适吗？', '今年找工作能顺利吗？',
                     '小王的先放放，换回我自己，查查我下个月的财运。', '那我明年呢？'):
            with self.subTest(text=text):
                route, _, task = routing.classify(text, [], PROFILE, {}, None, None, resumed=False,
                    test_chart=None, missing_birth=(), model_json=lambda *_: PROPOSALS[1],
                    catalog=(), app=True, reading_tools=True)
                self.assertEqual((route['route'], route['chart_request'], task), ('personal', 'self', False))
        with patch.object(advisory, 'model_json', return_value=dict(route='profile', fields=['date'])):
            answer, _ = advisory.answer('换回我本人，查下我的出生日期。', {}, PROFILE, None,
                on_mode=lambda mode: None, on_reading=lambda **kw: None)
            self.assertIn('1994年3月4日', answer)
