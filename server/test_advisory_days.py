"""Run dated lookups through the App dialogue and SQLite paths with synthetic data only."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import advisory
import advisory_days
import advisory_context
import almanac
import reading_context
import server
import storage
from test_gx_sync import sample
from test_ripple_chat import BIRTH, STILL
from test_shape_chat import PROFILE


class CalendarClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat('2026-12-20T17:04:00+08:00').astimezone(tz)


class RequestedDays(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        self.enterContext(patch('ripple_chat.now', return_value=CalendarClock.now(ZoneInfo('UTC'))))
        self.enterContext(patch.object(advisory, 'remote', side_effect=AssertionError('not offline')))
        self.enterContext(patch('streaming.open_upstream', side_effect=AssertionError('not offline')))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model))
        self.enterContext(patch('streaming.model_text', side_effect=self.model))
        self.routing = {'route':'chat', 'period_reference':'different', 'unavailable_periods':['day', 'hour']}
        self.draft = '无法排出这几天，先去查万年历。'
        self.payloads = []

    def model(self, system, data, purpose, emit=None):
        if purpose == 'routing':
            return self.routing.copy()
        self.assertEqual(purpose, 'answer')
        self.payloads.append(data)
        if emit is not None:
            emit(self.draft)
            return self.draft
        return {'answer':self.draft}

    def ask(self, question, *, recent=(), zone='Asia/Shanghai', profile=PROFILE, **kwargs):
        return advisory.answer(question, {'current_thread':list(recent)}, profile, sample(),
                               observation_context={'timezone':zone}, **kwargs)[0]

    def test_saved_app_turns_ignore_wrong_card_and_old_replies(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, 'DB', Path(folder) / 'offline.sqlite'))
        self.enterContext(patch.object(storage, 'stamp', return_value='2026-12-20T09:04:00Z'))
        storage.initialize()
        con = self.enterContext(closing(storage.conn()))
        with con:
            con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('a','a','unused',?)",
                        (json.dumps(BIRTH),))
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('a','a','user','active')")
            con.execute("INSERT INTO sessions VALUES(?,?,?)", (storage.token_hash('a'), 'a', 4102444800))
            con.execute("INSERT INTO conversations VALUES('c','a','新对话','0','0')")
            con.execute("INSERT INTO messages VALUES('q','c','old','user','明后天运势如何？','[]',?)", (storage.stamp(),))
            con.execute("INSERT INTO messages VALUES('a','c','old','assistant','明天没排出来，请你先去查万年历。','[]',?)",
                        (storage.stamp(),))
        def send(key, q):
            stream = Mock(spec=server.TurnStream)
            body = dict(client_id=key, content=q, shape_context=STILL,
                        observation_context={'timezone':'Asia/Shanghai'})
            saved = server.save_turn(con, 'a', 'a', 'c', body, stream=stream)['message']
            self.assertEqual(saved['content'], ''.join(data['text'] for (kind, data), _ in
                                                      stream.event.call_args_list if kind == 'delta'))
            self.assertNotIn('排不', saved['content'])
            self.assertNotIn('去查万年历', saved['detail'])
            self.assertEqual(storage.as_message(storage.turn_messages(con,'c',key)[-1]), saved)
            return saved

        result = send('ten', '之后10天的流日也能排出来吗？')
        self.assertIn('2026-12-30', result['content'])
        days = self.payloads[-1]['chart_reading']['periods']['day']['windows']
        self.assertEqual([row['requested_period'] for row in days], [f'2026-12-{n}' for n in range(21,31)])
        expected = '己巳 庚午 辛未 壬申 癸酉 甲戌 乙亥 丙子 丁丑 戊寅'.split()
        self.assertEqual([row['pillar']['ganzhi'] for row in days], expected)
        for n, pillar in enumerate(expected, 21):
            self.assertIn(f'2026-12-{n} {pillar}日', result['detail'])
        self.assertEqual(result['detail'].count('以甲为日主'), 10)
        for index, q in enumerate(('不用等到明天的话，要等到哪天？', '万年历可以直接查询吗？',
                                   '所以可以用万年历提前算运势吗？')):
            detail = send('r'+str(index), q)['detail']
            self.assertIn('可以提前排', detail)
            self.assertIn('2026-12-21 己巳日', detail)
            self.assertIn('2026-12-30 戊寅日', detail)
        self.assertIn('2026-12-22 庚午日', send('new', '那后天宜动还是宜静？')['detail'])
        self.assertEqual(con.execute("SELECT count(*) FROM ripple_readings").fetchone()[0], 0)

    def test_date_anchored_prose_cannot_replace_day_facts(self):
        self.draft = ('2026-12-22 今天是戊辰日，你一定会成功。\n'
                      '2026-12-21 合作前和对方确认好分工。\n'
                      '2026-12-24 无关内容不能混进来。')
        self.routing.update(route='personal', reading_focus=['hour'], asks_daily_fortune=True)
        card = dict(observed_at='2026-12-20T17:00:00+08:00', timezone='Asia/Shanghai',
                    day='戊辰', score=90, suitable=['散步'], avoid=['熬夜'])
        for q in ('明后天的运势', '12月21日、22日的财运', '2026-12-21到2026-12-22的运势',
                  '2026年12月21、22号的事业运', '明天和后天的运势', '12月21日，12月22日的运势'):
            with self.subTest(q=q):
                answer = self.ask(q, daily_fortune=card)
                self.assertIn('2026-12-21 己巳日', answer)
                self.assertIn('2026-12-22 庚午日', answer)
                self.assertIn('己为劫财', answer)
                self.assertIn('合作前和对方确认好分工', answer)
                self.assertIn('庚为食神', answer)
                self.assertIn('子午六冲', answer)
                for bad in ('戊辰', '成功', '无关内容', '流时', '未排出'):
                    self.assertNotIn(bad, answer)
                payload = self.payloads[-1]
                facts = payload['chart_reading']
                self.assertEqual(set(facts['periods']), {'day'})
                for key in ('daily_fortune', 'observation', 'unavailable_periods'):
                    self.assertNotIn(key, payload)
                    self.assertNotIn(key, facts)

    def test_comparisons_keep_every_date(self):
        clock = CalendarClock.now(ZoneInfo('Asia/Shanghai'))
        for q, days in (('明天上午，后天下午，哪天运势更好？', [21, 22]),
                        ('明天、后天，和大后天的运势如何？', [21, 22, 23])):
            with self.subTest(q=q):
                result = advisory_days.resolve(q, [], clock)
                self.assertEqual([date.day for date in result.dates], days)

    def test_dated_event_is_not_an_extra_requested_day(self):
        for q in ('今天是我生日，明天的运势如何？', '昨天面试，明天事业运怎么样？'):
            with self.subTest(q=q):
                self.ask(q)
                day = self.payloads[-1]['chart_reading']['periods']['day']
                self.assertEqual(day['requested_period'], '2026-12-21')

    def test_accessories_accompany_the_requested_days_only_when_wanted(self):
        answer = self.ask('明后天运势如何，分别佩戴什么五行饰品？')
        self.assertIn('2026-12-21 己巳日', answer)
        self.assertIn('日干己属土', answer)
        self.assertIn('日干庚属金', answer)
        answer = self.ask('不要推荐五行手串，只看明天财运')
        self.assertIn('2026-12-21 己巳日', answer)
        self.assertNotIn('搭配', answer)

    def test_public_calendar_and_missing_birth(self):
        answer = self.ask('明后天黄历日值宜忌？', profile=None, missing_birth=('出生日期',))
        for expected in ('执日，值神玄武', '会亲友', '忌开生坟、破土、行丧、安葬', '破日，值神司命',
                         '宜破屋、坏垣、治病、馀事勿取', '忌移徙、入宅'):
            self.assertIn(expected, answer)
        self.assertNotIn('生辰', answer)
        limited = self.ask('我后天的运势', missing_birth=('出生时分',))
        self.assertIn('庚午日', limited)
        self.assertIn('出生时分', limited)
        self.assertNotIn('日主', limited)
        self.assertFalse(self.payloads)

    def test_current_city_sets_requested_day_without_changing_live_card(self):
        local = ZoneInfo('Pacific/Honolulu')
        self.assertIn('2026-12-20 戊辰日', self.ask('明天运势', calendar_zone=local))
        self.assertIn('2026-12-21 己巳日', self.ask('北京时间明天运势', calendar_zone=local))

    def test_local_day_zone_and_history(self):
        for zone, expected in (('Asia/Shanghai','2026-12-21 己巳日'),
                               ('Pacific/Honolulu','2026-12-20 戊辰日'), ('Bad/Name','2026-12-21 己巳日')):
            self.assertIn(expected, self.ask('明日运势', zone=zone))
        self.assertIn('2026-12-21 己巳日', self.ask('按北京时间看明天的运势', zone='Pacific/Honolulu'))
        previous = [dict(role='user', content='明天的运势如何', at='2026-12-19T13:00:00Z'),
                    dict(role='assistant', content='12月31日的流日没有给出')]
        self.assertIn('2026-12-20 戊辰日', self.ask('那你到底排出来了吗？', recent=previous))
        self.assertIn('2026-12-22 庚午日', self.ask('那后天呢？', recent=previous))
        pair = [dict(role='user', content='明后天运势如何？')]
        for q in ('那21号和22号呢？', '这两天的宜忌呢？', '那我的财运呢？'):
            answer = self.ask(q, recent=pair)
            self.assertIn('2026-12-21 己巳日', answer)
            self.assertIn('2026-12-22 庚午日', answer)
        self.assertIn('2026-12-20 到 2026-12-22', self.ask('我近几天的运势如何'))
        self.assertIn('2026-12-21 到 2026-12-30', self.ask('我未来十天的运势如何'))
        self.assertIn('2027-01-02', self.ask('12月31日至1月2日的运势'))

    def test_month_boundaries_do_not_add_a_model_suggested_day_or_year(self):
        for layer, question, label in (
                ('day', '本月已经快完了，查我下月初到下月底的工作运。', '2027年1月'),
                ('day', '这个月快完了，从月初到月底我的财运怎么样？', '2026年12月'),
                ('year', '下个月快到了，从月初至月末我的财运怎么样？', '2027年1月')):
            with self.subTest(question=question):
                self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=[layer])
                state = {}
                self.ask(question, reading_state=state, on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
                self.assertEqual(state['current']['verified'], ['month'])
                self.assertEqual(state['current']['period_target'], label)
                self.assertEqual(set(self.payloads[-1]['chart_reading']['periods']), {'month'})

    def test_relative_year_matches_calendar_and_actual_period(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        app = dict(on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
        for question, key, label in (
                ('算算我自己下一年一月份出差顺不顺。', '2027-01', '2027年1月'),
                ('查我上一年十一月的事业运。', '2025-11', '2025年11月'),
                ('别展开一整年的，按我的盘看二〇二七年一月整月的财运。', '2027-01', '2027年1月')):
            with self.subTest(question=question):
                state = {}
                self.ask(question, reading_state=state, **app)
                facts = self.payloads[-1]
                self.assertEqual(set(facts['calendar_now']['civil_months']), {key})
                self.assertEqual(facts['chart_reading']['periods']['month']['requested_period'], label)
                self.assertEqual(state['current']['period_target'], label)
        self.assertEqual(state['current']['verified'], ['month'])

    def test_explicit_day_lookup_excludes_event_date(self):
        self.routing = dict(route='personal', chart_request='self', reading_focus=['month'])
        for question, date in (
                ('今天试岗，帮我按生辰说说我这一天运气好吗？', '2026-12-20'),
                ('项目排在明天，先查我今天全天的签约运吧。', '2026-12-20'),
                ('发布会定在今天，先查我明天一整天的试镜运吧。', '2026-12-21'),
                ('帮我查下一年一月五日的运势。', '2027-01-05'),
                ('查我上一年十一月二十日的工作运。', '2025-11-20')):
            with self.subTest(question=question):
                self.ask(question, on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
                day = self.payloads[-1]['chart_reading']['periods']['day']
                self.assertEqual(day['requested_period'], date)
                self.assertNotIn('windows', day)

    def test_full_periods_preserve_both_dates_and_skip_current_day(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['day'])
        app = dict(on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
        for q, layer, start, end in (
                ('按我的命盘查2026年12月1日至12月31日的财运。', 'month', '2026-12-01', '2027-01-01'),
                ('用我的八字看2027年1月1日到1月31日的运势。', 'month', '2027-01-01', '2027-02-01'),
                ('按我的盘查2028年2月1日至2月29日的财运。', 'month', '2028-02-01', '2028-03-01'),
                ('按我的命盘查2027年1月1日至2027年12月31日的财运。', 'year', '2027-01-01', '2028-01-01')):
            with self.subTest(q=q):
                state = {}
                self.ask(q, reading_state=state, **app)
                self.assertEqual(state['current']['verified'], [layer])
                periods = self.payloads[-1]['chart_reading']['periods']
                self.assertEqual(set(periods), {layer})
                segments = periods[layer]['civil_window']['segments']
                self.assertEqual(segments[0]['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(segments[-1]['until_exclusive'], end + 'T00:00:00+08:00')
        text = advisory_context.period_text('我2000年12月30日出生，查我从2027年2月2日到2027年2月8日的运势。')
        self.assertNotIn('2000', advisory_context.period_text('我出生于2000年12月30日运势如何？'))
        self.assertNotIn('2000', text)
        self.assertIn('2027年2月2日到2027年2月8日', text)

    def test_daily_detail_and_incomplete_ranges_stay_with_day_reader(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        app = dict(on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
        self.assertIn('共排出 31', self.ask('查我2027年1月1日至1月31日每天的财运。', **app))
        self.assertIn('共排出 28', self.ask('查我2028年2月1日至2月28日的财运。', **app))
        self.assertIn('请核对', self.ask('查我2027年2月1日至2月29日的财运。', **app))
        self.assertIn('请核对', self.ask('查我2027年1月1日至12月31日逐日的财运。', **app))
        self.assertIn('请核对', self.ask('按我的八字查2027年1月1日到12月31日我每天的运气。', **app))
        self.assertIn('共排出 31', self.ask('查我2027年1月1日至1月31日的财运。'))

    def test_a_polite_verb_does_not_shift_the_following_month(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        for question, label in (('帮我看一下下个月的事业运。', '2027年1月'), ('查我下下个月的财运。', '2027年2月')):
            self.ask(question)
            self.assertEqual(self.payloads[-1]['chart_reading']['periods']['month']['requested_period'], label)
        self.assertIn('2027-01-30', self.ask('帮我查一下下个月30日的财运。'))
        self.assertIn('请核对', self.ask('查我下下个月30日的财运。'))

    def test_adjacent_month_is_the_target_not_the_reference(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        for phrase, year, month in (
                ('过完这个月，再往后那一个月', 2027, 1),
                ('本月之后紧挨着的那个月', 2027, 1),
                ('十二月我准备去外地，紧接着那一个月', 2027, 1),
                ('过完2027年2月我就去上课，紧随其后的那个自然月', 2027, 3),
                ('我不等下个月了，想看本月整月', 2026, 12),
                ('本月没安排了，请看明年三月份的一整个公历月', 2027, 3),
                ('跳过下个月，往后再推一个月', 2027, 2),
                ('下个月再过一个月，也就是2027年2月', 2027, 2),
                ('2028年三月往前挪一个月', 2028, 2),
                ('2027年1月之前的那个月再往前看', 2026, 12),
                ('上个月再往前一个月', 2026, 10)):
            with self.subTest(phrase=phrase):
                state = {}
                self.ask('按我的盘看看' + phrase + '的事业运。', reading_state=state,
                         on_mode=lambda mode: None, on_reading=lambda **kwargs: None)
                facts = self.payloads[-1]
                target = f'{year}年{month}月'
                # The current month is already in calendar_now.month.
                extras = set() if (year, month) == (2026, 12) else {f'{year}-{month:02}'}
                self.assertEqual(set(facts['calendar_now'].get('civil_months', {})), extras)
                period = facts['chart_reading']['periods']['month']
                self.assertEqual(period['requested_period'], target)
                self.assertEqual(state['current']['period_target'], target)
                segments = period['civil_window']['segments']
                self.assertEqual(segments[0]['starts_at'], f'{year}-{month:02}-01T00:00:00+08:00')
                self.assertEqual(segments[-1]['until_exclusive'],
                                 f'{year + month // 12}-{month % 12 + 1:02}-01T00:00:00+08:00')

    def test_month_clarification_before_first_chart(self):
        self.routing = dict(route='personal', chart_request='self', reading_action='continue', reading_focus=['month'])
        history = [dict(role='user', content='想按我的八字看看事业。'),
                   dict(role='assistant', content='你想看哪段时间？'),
                   dict(role='user', content='按自然月算。'),
                   dict(role='assistant', content='好。')]
        for q in ('本月结束后紧接着那一个月我财运怎样？', '过完这个月，再往后那一个月，我事业运如何？',
                  '下月我工作运咋样？', '下个月我的事业运怎么样？'):
            with self.subTest(q=q):
                state = {}
                self.ask(q, recent=history, reading_state=state, on_mode=lambda mode: None, on_reading=lambda **kw: None)
                self.assertEqual(state['current']['period_target'], '2027年1月')
                window = self.payloads[-1]['chart_reading']['periods']['month']['civil_window']['segments']
                self.assertEqual(window[0]['starts_at'], '2027-01-01T00:00:00+08:00')
                self.assertEqual(window[-1]['until_exclusive'], '2027-02-01T00:00:00+08:00')
        with patch.object(advisory, 'analyze', return_value={}):
            self.ask('这个月我的工作运怎么样？', recent=history, reading_state={},
                     on_mode=lambda mode: None, on_reading=lambda **kw: None)
        window = self.payloads[-1]['chart_reading']['periods']['month']['civil_window']['segments']
        self.assertEqual(window[0]['starts_at'], '2026-12-01T00:00:00+08:00')
        self.assertEqual(window[-1]['until_exclusive'], '2027-01-01T00:00:00+08:00')
        answer = self.ask('下月我工作运咋样？', recent=history, profile=None, missing_birth=('出生日期',),
                          reading_state={}, on_mode=lambda mode: None, on_reading=lambda **kw: None)
        self.assertIn('出生日期', answer)
        history.extend([dict(role='user', content='换个话题，改一封邮件。'), dict(role='assistant', content='好。')])
        for q in ('过完本月，再往后那一个月我姐财运怎么样？', '紧接着那一个月呢？', '下个月我老板运势如何？',
                  '这个月过完，紧接着那一个月我工作安排怎么样？', '本月结束后紧接着那一个月我出差。我工作运怎么样？'):
            with self.subTest(q=q):
                state = {}
                self.ask(q, recent=history, reading_state=state, on_mode=lambda mode: None, on_reading=lambda **kw: None)
                self.assertNotIn('current', state)
                self.assertNotIn('chart_reading', self.payloads[-1])

    def test_adjacent_month_preserves_comparisons_and_non_month_requests(self):
        now = CalendarClock.now(ZoneInfo('Asia/Shanghai'))
        for text, expected in (
                ('比较这个月和下个月', [(2026, 12), (2027, 1)]),
                (advisory_context.period_text('2028年四月，换成八月'), [(2028, 8)]),
                (advisory_context.period_text('四月，改看八月和四月的比较'), [(2026, 4), (2026, 8)]),
                ('本月和下个月各有一场展会，两个整月分别看', [(2026, 12), (2027, 1)]),
                ('这个月开始跑业务，请看那一整个月', [(2026, 12)]),
                ('三月我去旅游，紧接着那一个月内会回来', [(2026, 3)]),
                ('从本月到下月', [(2026, 12), (2027, 1)]),
                ('2027年3月往后看一年的运势', [(2027, 3)]),
                ('本月之后，比较下个月和下下个月', [(2026, 12), (2027, 1), (2027, 2)]),
                ('下个月再往后那一个月和本月相比', [(2027, 2), (2026, 12)])):
            with self.subTest(text=text):
                result = advisory_context.calendar_targets(text, [], ['month'], now)
                self.assertEqual(result['month'], expected)
        self.assertNotIn('month', advisory_context.calendar_targets('农历三月之后的那个月', [], ['month'], now))
        self.assertIn('solar_months', advisory_context.calendar_targets('本月往后十二个月', [], ['month'], now))

    def test_relative_month_and_inclusive_start(self):
        prior = [dict(role='user', content='12月18日的运势')]
        self.assertIn('2027-01-01 庚辰日', self.ask('下个月1号的运势', recent=prior))
        self.assertIn('2026-11-01', self.ask('上月1日的运势'))
        self.assertIn('请核对', self.ask('下下个月30号的运势'))
        for term in ('开始三天', '起连续三天', '起三天'):
            with self.subTest(term=term):
                phrase = '从明天' + term
                self.ask(phrase + '的运势')
                rows = self.payloads[-1]['chart_reading']['periods']['day']['windows']
                self.assertEqual([(w['requested_period'], w['pillar']['ganzhi']) for w in rows],
                                 [('2026-12-21','己巳'), ('2026-12-22','庚午'), ('2026-12-23','辛未')])
                self.assertIn('2026-12-21 到 2026-12-23', self.ask(phrase, recent=prior))
        self.assertIn('2026-12-31 到 2027-01-02', self.ask('从12月31日起三天的运势'))
        self.assertIn('2026-12-18 到 2026-12-20', self.ask('从那天起三天的运势', recent=prior))
        self.assertIn('想从哪天开始看', self.ask('从那天开始三天的运势'))
        self.assertIn('想从哪天开始看', self.ask('从明后天起三天的运势'))

    def test_jie_and_zi_hour(self):
        self.ask('2028年2月4日我的运势')
        segments = self.payloads[-1]['chart_reading']['periods']['day']['civil_window']['segments']
        self.assertEqual([(s['year'],s['month'],s['day']) for s in segments],
                         [('丁未','癸丑','己未'),('戊申','甲寅','己未'),('戊申','甲寅','庚申')])
        self.assertEqual(segments[1]['starts_at'], '2028-02-04T15:31:13+08:00')
        self.assertEqual(segments[2]['starts_at'], '2028-02-04T23:00:00+08:00')
        self.assertTrue(all('hour' not in s for s in segments))
        self.assertIn('己巳日乙亥时', self.ask('明天22:59的流日和流时'))
        self.assertIn('庚午日丙子时', self.ask('明天23:00的流日和流时'))
        for q in ('2026-12-21 23:00的干支', '明天晚上十一点流时'):
            self.assertIn('2026-12-21 23:00 是庚午日丙子时', self.ask(q))
        self.assertIn('请核对', self.ask('明天25:00的流日和流时'))
        self.assertIn('请核对', self.ask('2027年2月29日的运势'))

    def test_dates_in_other_tasks_do_not_supply_a_target(self):
        clock = CalendarClock.now(ZoneInfo('Asia/Shanghai'))
        prior = [{'role':'user','content':'明天的运势'}]
        for q in ('翻译明后天的运势', '你说的“明天运势”是什么意思', '我朋友明天运势如何',
                  '明天的喜用神是什么', '1999年1月2日出生，看今年运势', '后天八卦怎么排',
                  '明天要出差', '未来十天的天气如何', '不要看明天的运势，讲个故事', '我的日柱是什么'):
            with self.subTest(q=q):
                self.assertIsNone(advisory_days.resolve(q, prior, clock))
        unrelated = prior + [dict(role='user', content='换个话题吧')]
        self.assertIsNone(advisory_days.resolve('那后天呢', unrelated, clock))
        self.routing.update(route='personal', chart_request='self')
        for question in ('我朋友明天的运势呢？', '帮我给老婆推荐适合她五行的手串'):
            self.ask(question)
            self.assertNotIn('chart_reading', self.payloads[-1])
            self.assertNotIn('saved_profile', self.payloads[-1])
        self.routing.update(route='personal', chart_request='other')
        self.ask('换个盘，明天运势如何？')
        self.assertNotIn('chart_reading', self.payloads[-1])
        self.assertNotIn('saved_profile', self.payloads[-1])

    def test_data_matches_app_calendar(self):
        self.assertIn(reading_context._JIE['calendar_sha256'], almanac.__doc__)
        self.assertEqual(len(almanac.DAYS), 720)


if __name__ == '__main__':
    unittest.main()
