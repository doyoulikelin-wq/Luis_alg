"""App message requests against a temporary account. Only the external GX call is stubbed."""
from contextlib import closing
from datetime import datetime
import json
import re
import unittest
from unittest.mock import patch

import advisory
import city_reading
import storage
import test_gx_sync
import test_shape_chat

EAST = dict(country='CN', province='浙江省', city='杭州市')
WEST = dict(country='US', province='California', city='Los Angeles')
ASK = '请按我所在的城市排明天十二时辰宜忌，方位和五行饰品怎么选？'


class CityReadingTests(unittest.TestCase):
    def setUp(self):
        self.app = test_shape_chat.ShapeChatTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.clock = self.enterContext(patch('ripple_chat.now', return_value=datetime.fromisoformat('2026-12-20T07:30:00+08:00')))

    def test_twelve_hours_match_home_and_replay_without_a_second_gx_call(self):
        raw = test_gx_sync.response()
        raw['timeline'] = []
        with patch.object(advisory, 'private_file', return_value='test'), patch.object(advisory, 'remote', return_value=raw) as gx:
            response = self.app.send(ASK, current_city=EAST, client='schedule')
            self.assertEqual(self.app.send(ASK, current_city=EAST, client='schedule'), response)
            gx.assert_called_once()
            self.assertEqual(gx.call_args.args[2]['samples'], [])
        reply = response['message']
        self.assertIn('杭州市当地 2026年12月21日，己巳日', reply['content'])
        detail = reply['detail']
        sample = next(line for line in detail.splitlines() if line.startswith('09:00–11:00'))
        self.assertIn(sample, reply['content'])
        self.assertNotIn('现在是', reply['content'])
        self.assertIn('23:00–01:00  甲子时', detail)
        self.assertIn('21:00–23:00  乙亥时', detail)
        self.assertEqual(len(re.findall('时 · 宜[动静]', detail)), 12)
        self.assertEqual(detail.count('，可选'), 12)
        self.assertIn('木（东', detail)
        self.assertIn('火（南', detail)
        self.app.advice.assert_not_called()

    def test_place_uses_its_own_clock_and_does_not_change_birthplace(self):
        q = '今天十二时辰宜忌'
        west = self.app.send(q, current_city=WEST, observation_context={'timezone':'Asia/Shanghai'})['message']
        self.assertIn('Los Angeles当地 2026年12月19日，丁卯日', west['content'])
        self.assertIn('戊申时', west['content'])
        east = self.app.send(q, current_city=EAST)['message']
        self.assertIn('杭州市当地 2026年12月20日，戊辰日', east['content'])
        self.assertIn('丙辰时', east['content'])
        self.assertIn('设置', self.app.send(ASK)['message']['content'])
        with closing(storage.conn()) as con:
            self.assertIn('上海', json.loads(con.execute("SELECT profile FROM accounts WHERE id='one'").fetchone()[0])['birthplace'])

    def test_rollover_and_unavailable_gx(self):
        self.clock.return_value = datetime.fromisoformat('2026-12-20T23:00:00+08:00')
        with patch.object(advisory, 'analyze', side_effect=storage.Fault(503, 'analysis_unconfigured', 'offline')):
            msg = self.app.send('按当前城市排十二时辰宜忌并推荐配饰', current_city=EAST)['message']
        self.assertIn('己巳日。现在是甲子时', msg['content'])
        self.assertIn('没取到本命喜用', msg['detail'])
        self.assertIn('日期不存在', self.app.send('2027年2月29日十二时辰宜忌', current_city=EAST)['message']['content'])

    def test_only_a_catalogue_city_is_trusted_and_unrelated_requests_fall_through(self):
        for value in (EAST | {'city': '未知'}, EAST | {'timezone':'UTC'}, [], EAST | {'city':[]}):
            with self.assertRaises(storage.Fault) as error:
                self.app.send(ASK, current_city=value)
            self.assertEqual(error.exception.code, 'invalid_city')
        for question in ('帮我翻译“当地十二时辰宜忌”', '十二时辰的由来是什么', '明后天的运势', '朋友的五行饰品怎么配',
                         '给老婆挑适合她五行的手串', '不要推荐五行手串，只看明天财运', '明后天运势如何，分别佩戴什么五行饰品？'):
            self.assertFalse(city_reading.request(question), question)
        self.app.send('今天吃点什么', current_city=EAST)
        self.app.advice.assert_called_once()
        self.assertNotIn('杭州市', repr(self.app.advice.call_args))
        self.assertEqual(self.app.advice.call_args.kwargs['calendar_zone'].key, 'Asia/Shanghai')

    def test_hourly_question_honors_explicit_date_and_asks_to_narrow_ranges(self):
        result = self.app.send('大后天的十二时辰宜忌', current_city=EAST)['message']
        self.assertIn('12月23日', result['content'])
        for question in ('明天和后天各个时辰安排表', '12月21日到23日的十二时辰宜忌'):
            self.assertIn('一天', self.app.send(question, current_city=EAST)['message']['content'])


if __name__ == '__main__':
    unittest.main()
