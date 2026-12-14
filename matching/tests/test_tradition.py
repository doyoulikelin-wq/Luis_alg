import json
import unittest

from matching.tradition import marriage, personal


# 人工组合，专用于区分日干、日支和流柱。
A = ('甲子', '丙寅', '甲寅', '甲子')
B = ('甲寅', '丙寅', '甲午', '丙寅')
FLOW = ('甲子', *B)


class PersonalTests(unittest.TestCase):
    def test_natal_modes_and_shared_conditions(self):
        result = personal(A, 'male', 'general')
        self.assertEqual(result, personal(A + FLOW, 'male', 'general'))
        self.assertEqual((result['seat'], result['day_ref']), ('比肩', 'D05'))
        self.assertEqual(result['stages'][2]['ref'], 'G04')
        rows = {row['key']: row for row in result['rows']}
        self.assertEqual(rows['同辈']['status'], 'T')
        self.assertEqual(rows['争执']['refs'], ['BJ-D', 'D05'])
        self.assertEqual(rows['争执']['status'], 'H')
        self.assertNotIn('争论', rows)
        self.assertEqual(rows['直言']['status'], 'V')
        self.assertNotIn('妻财', rows)
        json.dumps(result)

    def test_scene_gender_and_missing_hour(self):
        chart = ('甲子', '丙寅', '甲辰')

        def topics(gender, scene='partners'):
            result = personal(chart, gender, scene)
            self.assertEqual(len(result['stages']), 3)
            return {row['key']: row for row in result['rows']}

        male = topics('male')
        self.assertEqual(male['日偏男']['status'], 'T')
        self.assertNotIn('日偏女', male)
        self.assertIn('日偏女', topics('female'))
        unknown = topics('unknown')
        self.assertEqual(unknown['日偏女']['status'], 'U')
        self.assertIn('女', unknown['日偏女']['missing'])
        self.assertIn('时七杀', unknown['时缘']['missing'])
        team = topics('female', 'team')
        self.assertIn('机会', team)
        self.assertNotIn('日偏', team)
        self.assertTrue({'私情', '欺诈', '置产', '灾祸', '相生'}.isdisjoint(unknown))


class MarriageTests(unittest.TestCase):
    male = dict(id='a', gender='male', pillars=A)
    female = dict(id='b', gender='female', pillars=B)

    def test_joint_thresholds_and_roles(self):
        result = marriage(self.male, self.female, 'partners')
        self.assertEqual(result['status'], 'hit')
        self.assertEqual(result['male']['share'], 219/446)
        self.assertEqual(result['female']['share'], 19/35)
        self.assertEqual(result, marriage(self.female, dict(self.male, pillars=A + FLOW), 'partners'))
        self.assertNotIn('score', result)
        json.dumps(result)
        split = marriage(dict(self.male, pillars=(*A[:3], '庚午')), self.female, 'partners')
        self.assertEqual(split['status'], 'split')
        self.assertEqual(split['hypotheses'], {'1/3': True, '2/5': False})
        miss = marriage(self.male, dict(self.female, pillars=A), 'partners')
        self.assertEqual(miss['status'], 'miss')

    def test_grouped_rule_and_narrow_example_are_distinct(self):
        result = marriage(self.male, self.female, 'partners')
        self.assertEqual(result['status'], 'hit')
        self.assertFalse(result['narrow']['both_present'])
        left = dict(self.male, pillars='壬子 癸卯 甲寅 丙寅'.split())
        right = dict(self.female, pillars='己卯 丙子 戊午 辛酉'.split())
        narrow = marriage(left, right, 'partners')['narrow']
        self.assertTrue(narrow['both_present'])
        self.assertEqual(narrow['adverse_hypothesis'], {'五项复核': True, 'K5': True})

    def test_scope_and_missing_inputs(self):
        self.assertEqual(marriage(self.male, self.female, 'team')['status'], 'not_applicable')
        for changes, expected in ((dict(gender='male'), 'not_applicable'),
                                  (dict(gender='unknown'), 'unknown'),
                                  (dict(pillars=B[:3]), 'unknown')):
            result = marriage(self.male, dict(self.female, **changes), 'partners')
            self.assertEqual(result['status'], expected)
            self.assertNotIn('hypotheses', result)
