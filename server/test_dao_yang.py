"""Synthetic position checks. No stored interviews or birth records."""
import json
import unittest

from dao_yang import period_links, yang_evidence


STEMS, BRANCHES = '甲乙丙丁戊己庚辛壬癸', '子丑寅卯辰巳午未申酉戌亥'


def positions(chart):
    return yang_evidence(chart.split(), 'female')['facts']['女命伤劫位置核对']


class YangTest(unittest.TestCase):
    def test_full_day_cycle_unknown_hour(self):
        groups = {}
        for i in range(60):
            day = STEMS[i % 10] + BRANCHES[i % 12]
            row = positions('甲子 丙寅 ' + day)
            if row['日支正官'] != '未藏':
                groups.setdefault(row['日支正官'], set()).add(day)
                self.assertIsNone(row['月时分居'])
        self.assertEqual(groups, {
            '支本气': set('丙子 丁亥 庚午 辛巳'.split()),
            '支第二藏': set('甲戌 乙巳 戊辰 己亥 壬午'.split()),
            '支第三藏': set('丙辰 庚戌 癸巳'.split())})

    def test_strict_flanks_clash_is_not_independent(self):
        cases = 0
        for day in '丙子 丁亥 庚午 辛巳'.split():
            for month in '庚寅 辛卯 壬辰 癸巳 甲午 乙未 丙申 丁酉 戊戌 己亥 庚子 辛丑'.split():
                for i, branch in enumerate(BRANCHES):
                    hour = STEMS[(2 * STEMS.index(day[0]) + i) % 10] + branch
                    f = yang_evidence(['丙辰', month, day, hour], 'female')['facts']
                    if f['女命伤劫位置核对']['两支本气']:
                        self.assertTrue(any(v[0] in '月时' for v in f['日冲来自']))
                        cases += 1
        self.assertEqual(cases, 12)

    def test_slice_flanks_by_layer(self):
        for hour, expected in [('庚辰', (0,0,0)), ('辛巳', (1,1,1)), ('丙戌', (0,0,1)),
                               ('丙子', (0,0,0)), ('乙酉', (0,1,1))]:
            section = positions('辛未 癸巳 庚午 ' + hour)
            self.assertEqual(tuple(len(section[k]) for k in ('两干','两侧干或本气','月时分居')), expected)
        reverse = positions('己卯 丁丑 壬午 甲辰')
        self.assertEqual(reverse['三支同藏位'], ['劫财、伤官'])
        double = positions('辛未 乙未 丙子 甲午')
        self.assertEqual(len(double['两支任意藏位']), 2)

    def test_not_every_pair_is_a_flank(self):
        same = positions('壬子 壬子 丙子 甲午')
        self.assertIn('时', same['同柱伤劫'])
        self.assertEqual(same['月时分居'], [])
        self.assertNotIn('D03', yang_evidence('壬子 壬子 丙子 甲午'.split(), 'female')['teaching'])
        self.assertEqual(positions('丙戌 庚子 己亥 癸酉')['月时分居'], [])

    def test_peer_day_keeps_other_stars_separate(self):
        p = '己酉 己巳 己丑 己巳'.split()
        r = yang_evidence(p, 'male', ['己亥',None,None,None,None])
        self.assertEqual(r['facts']['明藏']['比肩'], ['年干己', '月干己', '日支本气己', '时干己'])
        self.assertIn('BJ-D/D05', r['teaching'])
        self.assertIn('BJ-0/再见', r['teaching'])
        self.assertIn('比肩', r['facts']['外来流层']['大运']['原局再见'])

    def test_candidates_only_on_principal_branch(self):
        f = yang_evidence(['丙辰', '甲午', '己卯'])['facts']
        self.assertEqual(f['干合候选五行在原局本属支'], {'土':['年辰']})
        self.assertIn('月支第二藏己', f['明藏']['比肩'])
        self.assertEqual(yang_evidence(['丙寅','甲午','己卯'])['facts']['干合候选五行在原局本属支'], {'土':[]})

    def test_stages_are_per_stem_not_per_person(self):
        # Column order is the ten stems, row order follows the twelve stages.
        branches = ('亥午寅酉寅酉巳子申卯','子巳卯申卯申午亥酉寅','丑辰辰未辰未未戌戌丑',
                    '寅卯巳午巳午申酉亥子','卯寅午巳午巳酉申子亥','辰丑未辰未辰戌未丑戌',
                    '巳子申卯申卯亥午寅酉','午亥酉寅酉寅子巳卯申','未戌戌丑戌丑丑辰辰未',
                    '申酉亥子亥子寅卯巳午','酉申子亥子亥卯寅午巳','戌未丑戌丑戌辰丑未辰')
        cycle = '长生 沐浴 冠带 临官 帝旺 衰 病 死 墓 绝 胎 养'.split()
        for stem, column in zip(STEMS, zip(*branches)):
            for state, branch in zip(cycle, column):
                month = ('丙' if BRANCHES.index(branch)%2==0 else '丁')+branch
                data = yang_evidence(['壬午', month, '己亥'])['facts']
                self.assertEqual(data['逐干十二宫']['月支'+branch][stem], state)

    def test_wealth_gender_stage_and_period(self):
        p = ['丙辰', '庚子', '己亥']
        r = yang_evidence(p, 'female', ['乙巳', '戊申', None, None, '戊辰'])
        f = r['facts']
        self.assertIn('D01', r['teaching'])
        self.assertNotIn('时', f['已知柱'])
        self.assertIsNone(f['女命伤劫位置核对']['月时分居'])
        self.assertEqual((f['日干查十二宫']['月'], f['月干自坐']), ('绝', '死'))
        self.assertEqual(f['逐干十二宫']['月支子']['丙'], '胎')
        self.assertEqual(f['逐干十二宫']['月支子']['己'], '绝')
        self.assertEqual(f['外来流层']['流年']['各干查此支']['丙'], '病')
        year = f['外来流层']['流年']
        self.assertEqual(year['明干'], '戊劫财')
        self.assertEqual((year['地支'],year['本气']),('申','庚'))
        self.assertEqual(year['藏干'],['庚伤官','壬正财','戊劫财'])
        self.assertIn('年辰、月子 半合候水', f['原局关系'])
        self.assertEqual(f['外来流层']['流年']['财干查此支'], {'正财壬':'长生', '偏财癸':'死'})
        self.assertNotIn('庚', f['同干明藏'])  # 流年申不能冒充月支藏庚
        self.assertTrue(any('三合水局三支齐备' in v for v in f['外来流层']['与流层有关']))
        self.assertEqual(json.loads(json.dumps(r)), r)
        self.assertIn('ZC-D/D01', yang_evidence(p, 'male')['teaching'])
        unknown = yang_evidence(p)
        self.assertNotIn('女命伤劫位置核对', unknown['facts'])
        self.assertNotIn('D01', unknown['teaching'])
        self.assertNotIn('年柱查元辰', unknown['facts']['神煞仅列已知字位'])

    def test_clash_and_punishment_are_separate(self):
        for chart, incoming, trio in [('甲寅 乙酉 丙申', '乙巳', '寅巳申'),
                                      ('乙未 庚申 辛丑', '庚戌', '丑戌未')]:
            natal = chart.split()
            f = yang_evidence(natal, flows=[None, incoming, None, None, None])['facts']
            self.assertEqual(f['原局关系'], yang_evidence(natal)['facts']['原局关系'])
            self.assertIn('六冲', str(f['原局关系']))
            self.assertNotIn('刑', str(f['原局关系']))
            flow = f['外来流层']['与流层有关']
            self.assertIn(trio + '三刑三支齐备', str(flow))
            self.assertTrue(all('流年' in line for line in flow))
        links = yang_evidence(['丙申', '乙巳', '甲寅'])['facts']['原局关系']
        for label in ('巳申刑', '寅巳刑', '六害', '六合候水', '六冲', '寅巳申三刑三支齐备'):
            self.assertIn(label, str(links))

    def test_pair_and_self_punishment(self):
        natal = {'年':'甲子', '月':'戊辰', '日':'甲子'}
        lines = period_links(natal, {'流年':'丁卯', '流月':'丙辰'})
        self.assertIn('年子、日子、流年卯 子卯刑', lines)
        self.assertIn('月辰、流月辰 自刑', lines)
        self.assertNotIn('自刑', str(yang_evidence(list(natal.values()))['facts']['原局关系']))
        self.assertNotIn('三刑', str(lines))

    def test_layers_do_not_backfill_half_or_full_groups(self):
        natal = {'年':'甲寅', '月':'戊辰', '日':'甲寅'}
        flows = {'流日':'戊申', '流年':'丙子', '流月':'丁卯'}
        lines = period_links(natal, flows)
        self.assertIn('月辰、流年子 半合候水', lines)
        self.assertIn('年/日寅、月辰、流月卯 三会木方三支齐备', lines)
        self.assertIn('月辰、流年子、流日申 三合水局三支齐备', lines)
        self.assertEqual([s for s in lines if '流日' not in s], period_links(natal, {**flows, '流日':None}))
        repeated = period_links(natal, {**flows, '流时':'甲辰'})
        self.assertEqual(sum('前已齐支' in s for s in repeated), 2)
        self.assertNotIn('前已齐支', str(lines))
        self.assertNotIn('半合', str(period_links(natal, {'流日':'戊申'})))
        self.assertNotIn('三合', str(period_links(natal, {'流日':'戊辰', '流年':'丙子'})))

    def test_bad_input(self):
        p = ['庚子','甲申','庚子']
        for args in [(p, 'v'), (p, 'male', ['丁卯']), (p, 'female', ['甲丑']*5),
                     (p[:2],), (p + [''],), (p + p,)]:
            with self.assertRaises(ValueError):
                yang_evidence(*args)
