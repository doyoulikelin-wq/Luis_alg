import unittest
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import admin_view as view


class Markup(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.tags, self.nodes, self.texts = [], [], []
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.nodes.append((tag, dict(attrs)))

    def handle_data(self, text):
        self.texts.append(text)


class AdminViewTests(unittest.TestCase):
    def test_archived_messages_and_missing_telemetry(self):
        turn = {'account': '甲', 'conversation_title': '原会话', 'conversation_id': 'c', 'client_id': 'x',
                'user': {'at': '2026-12-05T17:00:01Z', 'content': '两行\n文字'},
                'assistant': None, 'attempts': []}
        raw = view.render({'turns': [turn], 'next_cursor': None}, {})
        self.assertIn('2026-12-06 01:00:01+08:00', raw)
        self.assertIn('datetime="2026-12-05T17:00:01Z"', raw)
        self.assertIn('两行\n文字', raw)
        self.assertIn('尚无已保存的癸癸消息', raw)
        self.assertIn('此轮没有请求记录', raw)
        self.assertNotIn('消耗 0', raw)

    def test_attempts_shown_separately_with_login_and_request_source(self):
        attempt = {'started_at': '2026-12-03T23:40:55.100Z', 'finished_at': None,
                   'status': 'failed', 'response_ms': 18, 'login_ip': '192.0.2.2',
                   'login_at': '2026-12-01T15:01:00Z', 'request_ip': '2001:db8::3',
                   'chart': {'natal': {'day': '甲子'}, 'submitted_natal': {'day': '乙丑'},
                             'flow': {'luck': None, 'hour': '癸丑'}, 'hour_known': False},
                   'usage': {'status': 'partial', 'known_total_tokens': 14, 'total_tokens': None,
                             'reported_calls': 1, 'call_count': 2, 'calls': []}}
        other = dict(attempt, status='completed', usage={'status': 'no_calls'})
        turn = {'account': '乙', 'conversation_id': 'a', 'conversation_title': '题目',
                'user': {'content': '问'}, 'assistant': {'content': '答'}, 'attempts': [attempt, other]}
        text = ''.join(Markup(view.render({'turns': [turn]}, {})).texts)
        for phrase in ('第 1 次请求 · 失败', '第 2 次请求 · 已完成', '部分回执，已知合计 14', '消耗 0 token',
                       '本次会话登录 IP192.0.2.2', '消息请求 IP2001:db8::3', '响应耗时（毫秒）18',
                       '请求提交的本命', '甲子', '乙丑', '癸丑', '出生时辰未知'):
            self.assertIn(phrase, text)

    def test_call_diagnostics_preserve_attempt_status_and_legacy_calls(self):
        call = {'purpose': 'routing', 'model': 'example', 'total_tokens': 12}
        usage = {'calls': [dict(call, issue='invalid_format'), dict(call, format_retry=True),
                           dict(call, purpose='answer')]}
        text = ''.join(Markup(view.attempt_info({'status': 'completed', 'usage': usage}, 1)).texts)
        self.assertIn('已完成', text)
        self.assertNotIn('失败', text)
        self.assertIn('第 1 次 · 意图识别输出格式错误', text)
        self.assertIn('第 2 次 · 意图识别 · 自动重试', text)
        self.assertEqual(text.count('自动重试'), 1)
        self.assertIn('第 3 次 · 回答', text)
        for issue, expected in [('invalid_tool_call', '工具参数异常'), ('truncated', '输出被截断'),
                                ('refusal', '模型拒答或内容拦截'), ('private', '合计 12 token')]:
            raw = view.usage_info({'calls': [dict(call, issue=issue, finish_reason='private')]})
            self.assertIn(expected, raw)
            self.assertNotIn('private', raw)

    def test_content_account_ids_and_pagination_are_escaped(self):
        unsafe = '"\'><img src="https://example.invalid/pixel" onerror="bad">'
        bad = {'account': unsafe, 'conversation_title': unsafe, 'conversation_id': unsafe,
               'user': {'content': unsafe, 'at': unsafe}, 'assistant': None, 'attempts': []}
        dom = Markup(view.render({'turns': [bad], 'next_cursor': unsafe},
                                 {'account': unsafe, 'cursor': 'older', 'from': '2026-01-01T00:00:00Z',
                                  'limit': '25', 'token': 'private-argument'}))
        for tag, attrs in dom.nodes:
            self.assertNotIn(tag, ('script', 'img', 'link', 'iframe'))
            self.assertFalse(any(k.startswith('on') for k in attrs))
            for key in ('href', 'action'):
                if key in attrs:
                    self.assertTrue(attrs[key].startswith(view.ADMIN + '/'))
                    self.assertNotIn('private-argument', attrs[key])
        next_page = next(attrs['href'] for tag, attrs in dom.nodes if attrs.get('rel') == 'next')
        self.assertEqual(parse_qs(urlsplit(next_page).query)['cursor'], [unsafe])
        self.assertEqual(parse_qs(urlsplit(next_page).query)['account'], [unsafe])
        self.assertIn(unsafe, dom.texts)
        self.assertIn('回到第一页', dom.texts)

    def test_logins_json_page_and_filter_switching(self):
        dom = Markup(view.render_logins({'logins': [{'account': '<u>', 'at': '2026-12-05T21:00:00Z', 'ip': '::1'}],
                                         'next_cursor': 'next'},
                                        {'account': ['example'], 'conversation_id': 'chatonly', 'cursor': ['here']}))
        self.assertNotIn('u', dom.tags)
        self.assertIn('<u>', dom.texts)
        here = next(attrs['href'] for _, attrs in dom.nodes if attrs.get('href', '').startswith(view.ADMIN + '/logins?'))
        self.assertEqual(parse_qs(urlsplit(here).query), {'account': ['example'], 'cursor': ['here']})
        self.assertIn('没有符合条件的登录记录', view.render_logins({'logins': []}, {}))
        self.assertIn('没有符合条件的对话记录', view.render({'turns': []}, {}))


if __name__ == '__main__':
    unittest.main()
