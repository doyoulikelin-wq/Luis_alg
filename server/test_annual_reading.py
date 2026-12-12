"""Verify the actual writer inputs for App and test charts, with synthetic data."""
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import advisory
import lab_store
import reading_context
import storage
from test_gx_sync import ObservationClock, PILLARS

ZONE = ZoneInfo('Asia/Shanghai')
MONTHS = '庚寅 辛卯 壬辰 癸巳 甲午 乙未 丙申 丁酉 戊戌 己亥 庚子 辛丑'.split()


class AnnualReading(unittest.TestCase):
    def setUp(self):
        self.profile = dict(pillars=PILLARS, hour_known=True)
        self.memory = {'archive':[]}
        self.route = {'route':'personal','reading_focus':['chart'],'period_reference':'different',
                      'unavailable_periods':['year','month']}
        self.enterContext(patch.object(advisory,'datetime',ObservationClock))
        self.enterContext(patch.object(advisory,'model_json',side_effect=self.model))
        self.enterContext(patch.object(advisory,'analyze',side_effect=AssertionError('No fabricated GX sample')))
        self.text = self.enterContext(patch('streaming.model_text',side_effect=self.collect))

    def collect(self,system,data,purpose,emit):
        self.payload = data
        emit('测试答复')
        return '测试答复'

    def model(self,system,data,purpose):
        if purpose == 'routing':
            return self.route.copy()
        self.assertNotIn('solar_months',data.get('chart_reading',{}).get('periods',{}).get('month',{}))
        self.payload = data
        return {'answer':'测试答复'}

    def ask(self,text,lab=True):
        self.payload = {}
        ref = lab_store.chart_reference(text,self.memory,self.profile,'manual') if lab else None
        self.reply,_ = advisory.answer(text,self.memory,self.profile,None,test_chart=ref)
        self.memory['archive'].extend([dict(role=role,content=value,is_current=True)
                                      for role,value in [('user',text),('assistant',self.reply)]])
        return self.payload.get('chart_reading',{})

    def test_year_then_months_then_single_month_across_turns(self):
        self.route={'route':'chat'}
        for lab in (True,False):
            facts = self.ask('帮我看一下2027年的运势',lab)
            self.assertEqual(facts['periods']['year']['pillar']['ganzhi'],'丁未')
            facts = self.ask('那每个月呢？',lab)
            rows = facts['periods']['month']['solar_months']
            self.assertEqual((len(rows),rows[0]['ganzhi'],rows[-1]['ganzhi']),(12,'壬寅','癸丑'))
            facts = self.ask('那三月呢？',lab)
            march = facts['periods']['month']['civil_window']['segments']
            self.assertEqual([r['pillar']['ganzhi'] for r in march],['壬寅','癸卯'])
            self.assertEqual([r['year'] for r in march],['丁未','丁未'])

    def test_monthly_request_carries_boundaries_and_natal_relations(self):
        for q in ('2026年每个月的运势','2026年十二流月','逐月分析2026年事业运','看2026年12个月的运势'):
            facts = self.ask(q)
            self.assertFalse(facts.get('unavailable_periods'))
            self.assertNotIn('luck',facts['periods'])
            self.assertNotIn('observation',facts)
            period = facts['periods']['month']
            self.assertEqual(period['year'],'丙午')
            self.assertEqual([r['ganzhi'] for r in period['before_lichun']],['戊子','己丑'])
            rows = period['solar_months']
            self.assertEqual([r['ganzhi'] for r in rows],MONTHS)
            self.assertEqual(rows[0]['starts_at'],'2026-02-04T04:02:08+08:00')
            self.assertEqual(rows[-1]['ends_on_term'],'立春')
            self.assertTrue(any(r['interactions'] for r in rows))
            for a,b in zip(rows,rows[1:]):
                self.assertEqual(a['until_exclusive'],b['starts_at'])
        self.assertEqual(self.text.call_count,4)
        ny = reading_context.solar_months(2026,ZoneInfo('America/New_York'),facts['natal'])
        self.assertEqual(ny['solar_months'][0]['starts_at'],'2026-02-03T15:02:08-05:00')
        self.assertEqual(reading_context.solar_months(1824,ZONE,facts['natal'])['status'],'unavailable')

    def test_december_and_birth_year_are_not_annual_month_lists(self):
        annual = self.ask('他是2000年1月1日12点出生的，看看2026年每个月的运势')
        self.assertEqual(annual['periods']['month']['year'],'丙午')
        for q in ['2026年12月运势','2026年十二月的运势']:
            dec = self.ask(q)['periods']['month']
            self.assertNotIn('solar_months',dec)
            self.assertEqual([r['pillar']['ganzhi'] for r in dec['civil_window']['segments']],['己亥','庚子'])

    def test_selected_test_subject_and_real_other_people(self):
        self.route = {'route':'chat','chart_request':'other'}
        question = '这组八字是男命，请看他的家庭和2026年逐月运势'
        self.assertEqual(len(self.ask(question)['periods']['month']['solar_months']),12)
        self.assertEqual(self.ask('用刚才已保存的那个生辰')['periods']['month']['year'],'丙午')
        self.assertEqual(self.ask(question,False),{})
        self.assertEqual(self.ask('我妈妈身体不好，想请你看看她2027年的运势'),{})
        self.assertEqual(self.ask('翻译一下这组八字的2026年逐月运势'),{})
        self.assertEqual(self.ask('他哪一年可以结婚？')['comparison_years'],[2026,2027,2028,2029,2030])

    def test_birth_conflict_cannot_silently_change_the_subject(self):
        self.assertEqual(self.ask('他是2000年1月1日23点出生的，看看他的性格'),{})
        self.assertIn('调整',self.reply)
        self.assertEqual(self.ask('他的感情怎么样？'),{})
        self.assertIn('调整',self.reply)
        self.assertEqual(self.ask('看上方测试盘的2026年流年')['periods']['year']['pillar']['ganzhi'],'丙午')
        self.ask('看看他的2027年流年运势，四柱是甲子 乙丑 丙寅 丁卯')
        self.assertIn('调整',self.reply)

    def test_unreadable_model_json_retries_once_as_checked_text(self):
        def malformed(system,data,purpose):
            if purpose=='routing':
                return self.route
            raise storage.Fault(502,'model_response','incomplete JSON')
        def text(system,data,purpose,emit):
            self.assertEqual(data['chart_reading']['periods']['year']['pillar']['ganzhi'],'丙午')
            emit('立春后进入丙午年。')
        with patch.object(advisory,'model_json',side_effect=malformed),patch('streaming.model_text',side_effect=text) as stream:
            self.ask('2026年的运势')
            self.assertEqual(self.reply,'立春后进入丙午年。')
            stream.assert_called_once()
