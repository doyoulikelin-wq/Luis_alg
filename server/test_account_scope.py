"""The same account restriction applies to all writer and lookup paths."""
import unittest
from unittest.mock import patch

import reading_tools
import test_gx71_tools


class AccountScope(unittest.TestCase):
    def test_semantic_veto_precedes_profile_tool_memory_and_local_overrides(self):
        for scope in ('guest', 'relay', 'withhold', 'unclear'):
            with self.subTest(scope=scope):
                turns = test_gx71_tools.ScheduleTurns()
                turns.setUp()
                self.addCleanup(turns.doCleanups)
                turns.route = dict(route='personal', chart_request='self', reading_focus=['luck'],
                                   account_context=scope, memory_terms=['旅行'])
                with patch.object(reading_tools, 'lookup', side_effect=AssertionError('tool ran')):
                    turns.ask('请按我的生辰排一下大运表')
                self.assertTrue(turns.routed)
                data = turns.writers[-1]
                self.assertEqual(data['answer_mode'], 'renli')
                self.assertFalse(data['profile_saved'])
                self.assertFalse({'chart_reading', 'saved_profile', 'prior_reading', 'companion'} & data.keys())
                self.assertEqual(data['memory'], {'current_thread': []})

    def test_handover_outside_history_window_reaches_the_app(self):
        turns = test_gx71_tools.ScheduleTurns()
        turns.setUp()
        self.addCleanup(turns.doCleanups)
        turns.ask('我把平板交给同事了。')
        for _ in range(7):
            turns.ask('再等一下。')
        turns.route = dict(route='profile', fields=['date'], chart_request='self')
        self.assertNotIn('2000年', turns.ask('查我的出生日期。')['content'])
        turns.ask('我把平板拿回来了。')
        self.assertIn('2000年1月1日', turns.ask('查我的出生日期。')['content'])

    def test_route_contract(self):
        for context in ('normal', 'guest', 'relay', 'unclear', 'withhold'):
            reading_tools.validate_route(dict(route='chat', account_context=context), photo=False, reading=True)
        with self.assertRaises(ValueError):
            reading_tools.validate_route(dict(route='personal', account_context='arbitrary'), photo=False, reading=True)
