import json
import unittest

from material_excerpts import extract_span


class MaterialExcerptsTest(unittest.TestCase):
    def test_byte_identical_character_slices(self):
        text = '首\r\n原文𠮷。\n末'
        self.assertEqual(extract_span(text, {'start': 3, 'end': 7}), '原文𠮷。')
        root = json.dumps(text)
        self.assertEqual(extract_span(root, {'pointer':'','start':3,'end':7}), '原文𠮷。')
        nested = json.dumps({'A/B': [{'~': text}]})
        self.assertEqual(extract_span(nested, {'pointer':'/A~1B/0/~0','start':3,'end':7}), '原文𠮷。')

    def test_invalid_locations_fail(self):
        for piece in ({'pointer':'/','start':0,'end':1}, {'start':0,'end':1200},
                      {'pointer':'label','start':0,'end':1}, {'pointer':'/a','start':0,'end':1}):
            with self.subTest(piece=piece), self.assertRaises((KeyError, ValueError)):
                extract_span('{"a":3}', piece)
