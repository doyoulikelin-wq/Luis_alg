"""Inspect the calendar facts actually sent to each writer without model or network access."""
from datetime import datetime
import unittest
from unittest.mock import patch

import advisory
from test_gx_sync import PROFILE


class ClockContext(unittest.TestCase):
    def test_title_and_text_must_match_the_same_selected_source(self):
        sources={'a':{'book':'甲书','chapter':'甲篇','quote':'示例甲句。'},
                 'b':{'book':'乙书','chapter':'乙篇','quote':'示例乙句。'}}
        for quoted in ('“示例乙句”','〖引2〗'):
            for name, ok in [('甲书',False),('乙书',True),('乙篇',True),('无此书',False)]:
                chunks=[]
                writer=advisory.CitedProse(sources,['a','b'],advisory.quote_options(sources),chunks.append,'')
                for char in f'《{name}》说{quoted}。':
                    writer.feed(char)
                result=writer.finish()
                self.assertEqual(result,''.join(chunks))
                self.assertEqual('示例乙句' in result,ok)
                self.assertEqual(writer.verified_ids,{'b'} if ok else set())

    def test_ten_gods_are_explainable_without_a_book_hit(self):
        self.ask('正财和偏财按什么分？','theory')
        definitions = ' '.join(self.writer['native']['definitions'])
        self.assertIn('正财按天干相对日主的生克和阴阳来定，属日主所克，与日主阴阳相反', definitions)
        self.assertIn('偏财按天干相对日主的生克和阴阳来定，属日主所克，与日主阴阳相同', definitions)

    def ask(self, question, route, *, lab=False, zone='Asia/Shanghai', at='2026-12-15T18:35:54Z'):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(at.replace('Z','+00:00')).astimezone(tz)

        def capture(system, data, purpose, emit=None):
            if purpose == 'routing':
                self.router = data
                return {'route':route, 'reading_focus':['year'] if '明年' in question else ['month']}
            self.system, self.writer = system, data
            if emit:
                emit('测试')
                return '测试'
            return {'answer':'测试'}

        history = {'archive':[dict(role='user',content='之前聊过历法',at='2026-12-15T18:00:00Z',is_current=True)]}
        with (patch.object(advisory,'datetime',Clock),
              patch.object(advisory,'model_json',side_effect=capture),
              patch('streaming.model_text',side_effect=capture),
              patch.object(advisory.classics_search,'retrieve',return_value={}),
              patch.object(advisory.classics_search,'database_available',return_value=True),
              patch.object(advisory,'remote',side_effect=AssertionError('offline'))):
            advisory.answer(question,history,PROFILE,None,observation_context={'timezone':zone},
                            test_chart='selected' if lab else None,on_delta=None if lab else lambda part: None)
        self.assertEqual(history['archive'][0]['at'],'2026-12-15T18:00:00Z')
        self.assertEqual(self.writer['route'],route)
        self.assertEqual(self.writer['calendar_now']['at'],self.router['calendar_now']['at'])
        return self.writer['calendar_now']

    def test_civil_and_solar_month_can_be_on_opposite_sides_of_half(self):
        a=self.ask('按节气月算，这个月过了一半吗？','personal')
        self.assertIn('公历12月经过约15.1天，全长约31.0天，未过半',a['month_progress'])
        self.assertIn('节气月庚子经过约8.7天',a['month_progress'])
        b=self.ask('这个月过半了么？','chat',at='2026-12-17T12:00:00Z')
        self.assertTrue(b['month_progress'].endswith('未过半。'))
        self.assertIn('已过半。节气月',b['month_progress'])

    def test_local_date_and_month_across_app_lab_and_routes(self):
        for route in ('theory','chat','personal'):
            for lab in (True,False):
                with self.subTest(route=route,lab=lab):
                    clock = self.ask('今天算交了子月了吗？这个月要到哪一天才结束？',route,lab=lab)
                    self.assertEqual(clock['date'],'2026-12-16')
                    self.assertEqual(self.writer['memory']['archive'][0]['at'],'2026-12-16T02:00:00+08:00')
                    self.assertEqual(clock['month'],dict(ganzhi='庚子',starts_on_term='大雪',ends_on_term='小寒',
                        starts_at='2026-12-07T10:52:32+08:00',until_exclusive='2027-01-05T22:09:58+08:00'))
                    self.assertIn('calendar_now',self.system)

    def test_same_instant_different_local_dates_and_missing_zone(self):
        clock = self.ask('子月结束了吗？','theory',zone='America/New_York')
        self.assertEqual(clock['date'],'2026-12-15')
        self.assertEqual(clock['month']['until_exclusive'],'2027-01-05T09:09:58-05:00')
        self.assertEqual(self.ask('今天几号？','chat',zone=None)['timezone_basis'],'beijing_fallback')

    def test_full_solar_year_is_separate_from_civil_window(self):
        for lab in (False,True):
            clock = self.ask('明年是羊年，冲太岁放到我自己的八字里怎么看？','personal',lab=lab)
            year = self.writer['chart_reading']['periods']['year']
            self.assertEqual(year['civil_window']['segments'][-1]['until_exclusive'],'2028-01-01T00:00:00+08:00')
            self.assertEqual(year['pillar']['ganzhi'],'丁未')
            self.assertEqual(year['until_exclusive'],'2028-02-04T15:31:13+08:00')
            self.assertEqual(year['until_exclusive'],clock['solar_years']['2027']['until_exclusive'])

    def test_lunar_eve_after_before_and_on_lichun(self):
        clock = self.ask('明年春节回家，除夕那天按八字算是哪一年的哪个月？','theory')
        self.assertEqual(clock['festivals']['2027春节']['date'],'2027-02-06')
        self.assertEqual(clock['festivals']['2027除夕']['segments'],[
            {'from':'2027-02-05T00:00:00+08:00','year':'丁未','month':'壬寅'}])
        days = self.ask('2019年和2023年除夕分别是什么年和月？','chat',lab=True)['festivals']
        self.assertEqual(days['2023除夕']['segments'][0]['year'],'壬寅')
        self.assertEqual(days['2019除夕']['segments'],[
            {'from':'2019-02-04T00:00:00+08:00','year':'戊戌','month':'乙丑'},
            {'from':'2019-02-04T11:14:21+08:00','year':'己亥','month':'丙寅'}])

    def test_next_festival_uses_each_local_day_boundary(self):
        for question, at, year in (
            ('下个春节是哪天？','2026-12-16T00:00:00Z',2027),
            ('即将到来的除夕是几号？','2026-12-16T00:00:00Z',2027),
            ('下一个除夕呢？','2027-02-04T15:59:59Z',2027),
            ('下一个除夕呢？','2027-02-04T16:00:00Z',2028),
            ('下个春节呢？','2027-02-04T16:00:00Z',2027),
            ('下个春节呢？','2027-02-05T16:00:00Z',2028),
            ('今年春节是几号？','2027-02-05T16:00:00Z',2027),
        ):
            with self.subTest(question=question,at=at):
                facts = self.ask(question,'chat',at=at)
                self.assertEqual(set(facts['festivals']),{f'{year}春节',f'{year}除夕'})
                self.assertEqual(list(facts['solar_years']),[str(year)])

    def test_holiday_followup_uses_user_year_at_time_of_request(self):
        now = datetime.fromisoformat('2027-01-01T00:01:00+08:00')
        recent = [dict(role='user',content='明年春节是哪天？',at='2026-12-31T23:59:00+08:00'),
                  dict(role='assistant',content='2028年。')]
        for text, year in [('那除夕呢？',2027),('明年除夕呢？',2028)]:
            facts = advisory.calendar_context(text,recent,now)
            self.assertEqual(list(facts['solar_years']),[str(year)])
        recent.append(dict(role='user',content='2019年工作如何？'))
        self.assertIn('2027除夕',advisory.calendar_context('那除夕呢？',recent,now)['festivals'])

    def test_lichun_rollover_is_inclusive(self):
        for second, pillars in [('17',('丙午','辛丑')),('18',('丁未','壬寅'))]:
            clock = self.ask('现在过立春了吗？','theory',at='2027-02-04T01:46:'+second+'Z')
            self.assertEqual((clock['year']['ganzhi'],clock['month']['ganzhi']),pillars)
