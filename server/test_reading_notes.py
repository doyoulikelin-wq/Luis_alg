"""Synthetic charts for the contemporary notes. No private text or archive ids."""
import unittest

import reading_context
import reading_notes as notes


def look(day, *, year='甲寅', month='丙寅', hour='甲子', gender=None):
    raw = dict(year=year, month=month, day=day, hour=hour)
    profile = dict(pillars=raw, hour_known=bool(hour), gender=gender)
    return notes.references(reading_context.build(profile, ())['natal'])


class ReadingNotesTests(unittest.TestCase):
    def test_positions_and_day_cycle(self):
        stems = '甲乙丙丁戊己庚辛壬癸'
        branches = '子丑寅卯辰巳午未申酉戌亥'
        # Independent full cycles in branch order, including the earth/fire convention.
        for stem, at_zi in zip(stems, (1, 6, 10, 9, 10, 9, 7, 0, 4, 3)):
            with self.subTest(stem=stem):
                steps = 1 if stem in '甲丙戊庚壬' else -1
                self.assertEqual([notes.stage(stem, b) for b in branches],
                                 [notes.STAGES[(at_zi + steps * n) % 12] for n in range(12)])
        refs = set(look('甲子', year='己巳')['check'])  # year stem explicitly carries 正财
        for i in range(60):
            day = stems[i % 10] + branches[i % 12]
            data = look(day, year=day, month=day, hour=day)
            refs.update(data['check'])
            refs.update(s.split()[0] for s in data['stages'].values())
            self.assertEqual(len([key for key in data['check'] if key.startswith('D')]), 1)
        expected = {code + '-' + k for code in ('ZC','PC','QS','ZG','SS','BJ') for k in '0YMDH'}
        expected.update(f'D{i:02d}' for i in range(1, 11))
        expected.update(f'G{i:02d}' for i in range(1, 13))
        self.assertEqual(refs, expected)

    def test_same_pillars_keep_shared_facts_but_select_one_kinship(self):
        woman, man, unknown = [look('甲寅', month='庚午', gender=g) for g in ('female','male',None)]
        self.assertEqual(woman['check'], man['check'])
        self.assertEqual(woman['stages'], unknown['stages'])
        self.assertEqual(unknown['specific'], {})
        self.assertEqual(unknown['scope'], 'unknown')
        self.assertIn('伴侣', woman['specific']['QS-0'])
        self.assertIn('儿子', man['specific']['QS-0'])
        self.assertIn('月干透杀', woman['specific']['QS-M'])
        self.assertNotIn('QS-M', man['specific'])
        hidden = look('甲寅', month='壬申', gender='female')
        self.assertIn('QS-M', hidden['check'])
        self.assertNotIn('月干透杀', hidden['specific']['QS-M'])

    def test_only_a_day_seat_selects_a_verse_or_gendered_day_exception(self):
        data = look('戊午', month='戊午', hour='己未', gender='female')
        self.assertIn('日刃', data['specific']['G05'])
        self.assertNotIn('日刃', data['stages']['month'])
        self.assertIn('时柱缺解', data['stages']['hour'])
        self.assertIn('D08', data['check'])
        self.assertNotIn('BJ-D', data['check'])
        self.assertNotIn('D06', data['check'])
        self.assertNotIn('日刃', look('丁巳', gender='female')['specific']['G05'])
        self.assertNotIn('G05', look('戊申', month='戊午', gender='female')['specific'])

    def test_known_missing_and_hidden_are_distinct(self):
        empty = look('甲子', year='甲子', month='乙亥', gender='male')
        self.assertIn('明藏未见财', empty['check']['PC-0'])
        partial = look('甲子', year='甲子', month='乙亥', hour=None, gender='male')
        self.assertNotIn('hour', partial['stages'])
        self.assertNotIn('PC-0', partial['check'])
        hidden = look('甲子', year='甲子', month='乙亥', hour='丙寅', gender='male')
        self.assertIn('偏财', hidden['specific']['PC-0'])
        self.assertNotIn('PC-H', hidden['check'])
        self.assertNotIn('ZC-Y', look('甲子', year='乙丑')['check'])

    def test_no_seat_for_day_stem_or_secondary_qi(self):
        # First hidden stem is companion. No automatic conflict inference from the verse.
        data = look('甲寅', gender='male')
        self.assertIn('BJ-D', data['check'])
        self.assertIn('D05', data['check'])
        self.assertNotIn('PC-D', data['check'])
        self.assertNotIn('SS-D', data['check'])
        self.assertNotIn('D02', data['check'])
        self.assertIn('喜忌', data['check']['BJ-D'])
