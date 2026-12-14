from math import nan
import unittest

from matching.calibration import fit, predict, sign
from matching.contrast import CORE


def example(x):
    return {**dict.fromkeys(CORE, 0.), 'delta': x}


class CalibrationTests(unittest.TestCase):
    def test_balanced_classes_with_a_free_intercept_and_constant_columns(self):
        # Center 3, scale 1, Gram 4, coefficient 4/(4+1) for one feature.
        records = [(example(2), '-')]*3 + [(example(4), '+')]
        model = fit(records, extended=False, penalty=1)
        self.assertEqual(list(model['coefficients']), ['delta'])
        self.assertAlmostEqual(predict(model, example(4)), .8)
        self.assertAlmostEqual(predict(model, example(2)), -.8)
        self.assertEqual(sign(predict(model, example(3))), '0')

    def test_collinear_features_and_changed_units(self):
        data = [{**example(x), 'fit': -100*x} for x in (-1, 1)]
        model = fit(zip(data, '-+'), extended=False, penalty=1)
        self.assertAlmostEqual(model['coefficients']['delta'], .4)
        self.assertAlmostEqual(model['coefficients']['fit'], -.4)
        self.assertAlmostEqual(predict(model, data[1]), .8)

    def test_undecided_answers_must_be_handled_explicitly(self):
        for labels in ('+', '', '+-?', '-0+'):
            with self.assertRaises(ValueError):
                fit([(example(0), y) for y in labels], extended=False, penalty=1)
        with self.assertRaises(ValueError):
            sign(nan)
        self.assertEqual([sign(x) for x in (-2e-10, -1e-10, 1e-10, 2e-10)], list('-00+'))
