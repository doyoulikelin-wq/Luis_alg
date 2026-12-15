"""On a chosen chart, a requested period must never inherit the current hour."""
from datetime import datetime
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import dao_dialogue as d
import lab_store
from storage import Fault


class DaoCalendar(unittest.TestCase):
    zone = ZoneInfo('Asia/Shanghai')
    now = datetime(2026, 12, 15, 20, 15, tzinfo=zone)
    person = {'pillars': '甲辰 丙子 己亥 癸酉'.split(), 'gender': 'male'}

    def request(self, text, recent=()):
        return d._calendar(text, [{'user': q} for q in recent], self.now)

    def test_periods_do_not_swallow_a_birth_or_inherit_the_wrong_year(self):
        for q in ('2026/12', '2026-12', '2026年12月'):
            targets, day = self.request(q)
            self.assertEqual(targets['month'], [(2026, 12)])
            self.assertFalse(day)
        self.assertEqual(self.request('那每个月呢？', ['看2028流年'])[0]['solar_months'], [(2028, 1)])
        self.assertEqual(self.request('请看2026每个月', ['看2028流年'])[0]['solar_months'], [(2026, 1)])
        self.assertEqual(self.request('我2000年1月7日出生，看2028年2月4日')[1]['日期'], '2028-02-04')
        self.assertEqual(self.request('对照7点复核'), ({}, {}))

    def test_explicit_time_and_missing_time(self):
        self.assertEqual(self.request('明天下午3点半')[1]['时点'], '2026-12-16T15:30:00+08:00')
        self.assertEqual(self.request('2026-12-11 20:00')[1]['时点'], '2026-12-11T20:00:00+08:00')
        self.assertEqual(self.request('明天的流日')[1]['日柱'], '甲子')
        self.assertIn('限制', self.request('农历2月4日')[1])
        for q in ('2月31日', '2026-12-12 27:18', '2028-02-05 13:64'):
            with self.subTest(q=q), self.assertRaises(Fault):
                self.request(q)

    def test_annual_evidence_separates_wealth_and_interactions(self):
        with patch.object(d.advisory, 'model_json', return_value={}), patch.object(
                d, 'model_text', side_effect=lambda s,b,r,publish: publish('看立春前后。')) as model:
            result = d.answer([self.person], 'basic', 'general', '2028流年', [], self.now, self.zone)
        facts = model.call_args.args[1]['evidence']
        self.assertNotIn('clock', facts)
        c = facts['charts'][0]
        self.assertIsNone(c['gx']['flow'])
        self.assertIsNone(c['layers'])
        self.assertNotIn('外来流层', c['yang']['facts'])
        before, after = c['calendar'][0]['流层核对']
        self.assertEqual(before['流年']['柱'], '丁未')
        self.assertEqual(after['流年']['柱'], '戊申')
        self.assertEqual(after['流年']['财干查此支'], {'正财壬': '长生', '偏财癸': '死'})
        self.assertIn('三合水局三支齐备', str(after['与流层有关']))
        self.assertIn('六害', str(after['与流层有关']))
        self.assertIn('天干五合候火', str(after['与流层有关']))
        self.assertNotIn('大运', after)
        display = result['evidence']['display']
        self.assertIn('戊申', display['target'])
        self.assertIsNone(display['charts'][0]['current'])

    def test_day_can_cross_term_then_zi_hour(self):
        rows = d._windows(self.person, self.request('2028年2月4日')[0], self.now)[0]['流层核对']
        self.assertEqual([(x['流年']['柱'], x['流月']['柱'], x['流日']['柱']) for x in rows],
                         [('丁未', '癸丑', '己未'), ('戊申', '甲寅', '己未'), ('戊申', '甲寅', '庚申')])
        self.assertEqual(rows[1]['起'], '2028-02-04T15:31:13+08:00')
        self.assertEqual(rows[2]['起'], '2028-02-04T23:00:00+08:00')
        self.assertTrue(all('流时' not in r for r in rows))

    def test_month_boundaries_and_year_are_consistent(self):
        annual, monthly = d._windows(self.person, self.request('2026年逐月')[0], self.now)
        self.assertEqual(monthly['立春后'], '丙午')
        self.assertEqual(annual['节气分段'][-1][0], monthly['十二流月'][0][1])
        self.assertEqual([r['流月']['柱'] for r in monthly['流层核对']],
                         '庚寅 辛卯 壬辰 癸巳 甲午 乙未 丙申 丁酉 戊戌 己亥 庚子 辛丑'.split())
        self.assertTrue(all(r['流年']['柱'] == '丙午' for r in monthly['流层核对']))

    def test_only_verified_birth_can_split_luck_in_a_calendar_year(self):
        profile = dict(calendar='solar', year=2000, month=1, day=7, hour=12, minute=0,
                       hour_known=True, birth_timezone='Asia/Shanghai', gender='male')
        profile['pillars'] = lab_store.birth_pillars(profile)
        person = dict(pillars=list(profile['pillars'].values()), gender='male', profile=profile)
        rows = d._windows(person, self.request('2030年')[0], self.now)[0]['流层核对']
        self.assertEqual([r['大运']['柱'] for r in rows], ['甲戌', '甲戌', '癸酉'])
        self.assertEqual(rows[-1]['起'], '2030-05-22T12:00:00+08:00')
        self.assertEqual(rows[-2]['止不含'], rows[-1]['起'])


if __name__ == '__main__':
    unittest.main()
