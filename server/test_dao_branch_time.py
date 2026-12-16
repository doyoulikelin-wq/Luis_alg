"""Branch hours on a civil date are intervals, including both portions of Zi."""
from datetime import datetime
import unittest
from zoneinfo import ZoneInfo

import dao_dialogue as d


class DaoBranchTime(unittest.TestCase):
    now = datetime(2026, 12, 15, 20, 15, tzinfo=ZoneInfo('Asia/Shanghai'))
    person = {'pillars': '甲辰 丙子 己亥 癸酉'.split(), 'gender': 'male'}

    def test_spoken_hour_keeps_minutes_and_is_not_a_list_index(self):
        for text, clock in [('今天上海凌晨两点半排到时柱','02:30'),
                            ('今天晚上十一点零五分','23:05'),('今天中午十二点','12:00')]:
            _, day = d._calendar(text, [], self.now)
            self.assertEqual(day['时点'][11:16],clock)
        self.assertEqual(d._calendar('按你说的两点对比',[],self.now), ({},{}))

    def window(self, question):
        targets, day = d._calendar(question, [], self.now)
        self.assertNotIn('时点', day)
        calendar = d._windows(self.person, targets, self.now)
        label = d._target_label({'target_day': day, 'charts': [{'calendar': calendar}]})
        return calendar[0]['流层核对'], label

    def test_zi_uses_distinct_day_stems_at_opposite_ends(self):
        rows, label = self.window('2028-02-04 子时')
        self.assertEqual([(r['起'][11:16], r['止不含'][:16], r['流日']['柱'], r['流时']['柱']) for r in rows],
                         [('00:00', '2028-02-04T01:00', '己未', '甲子'),
                          ('23:00', '2028-02-05T00:00', '庚申', '丙子')])
        self.assertIn('己未日甲子时', label)
        self.assertIn('庚申日丙子时', label)

    def test_jie_splits_a_single_branch_and_stem_is_recomputed(self):
        rows, label = self.window('2028年2月4日己未日庚申时，看这2点')
        before, after = rows
        self.assertEqual(before['起'][11:16], '15:00')
        self.assertEqual(after['止不含'][11:16], '17:00')
        self.assertEqual(before['止不含'], after['起'])
        self.assertEqual(after['起'], '2028-02-04T15:31:13+08:00')
        self.assertEqual([(r['流年']['柱'], r['流月']['柱'], r['流时']['柱']) for r in rows],
                         [('丁未', '癸丑', '壬申'), ('戊申', '甲寅', '壬申')])
        self.assertIn('壬申时', label)
        self.assertNotIn('庚申时', label)

    def test_birth_and_natal_pillars_do_not_supply_the_hour(self):
        for q in ('第1点', '看这 2 点', '2000年1月7日午时出生', '出生于2000-01-07 甲子时',
                  '本命时柱是甲子时', '2000年1月7日午时，只看本命'):
            with self.subTest(q=q):
                self.assertEqual(d._calendar(q, [], self.now), ({}, {}))
        rows, _ = self.window('2000年1月7日午时出生，核对2028年2月4日，本命甲子时')
        self.assertTrue(all('流时' not in r for r in rows))

    def test_needs_a_resolved_date(self):
        for q in ('申时的流时', '2月4日申时', '2028年申时', '2028年2月4日申时和2028年2月5日申时'):
            with self.subTest(q=q):
                targets, day = d._calendar(q, [], self.now)
                self.assertNotIn('hour', targets)
                self.assertIn('限制', day)
        rows, _ = self.window('今天午时的流时')
        self.assertEqual(rows[0]['起'], '2026-12-15T11:00:00+08:00')
        self.assertEqual(rows[0]['止不含'], '2026-12-15T13:00:00+08:00')


if __name__ == '__main__':
    unittest.main()
