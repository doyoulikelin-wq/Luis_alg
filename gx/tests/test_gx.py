"""Offline regression examples using only constructed inputs."""
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from run import rank
import bazi_universal_120_v2 as core
import universal_backend as adapter


class FavorableRanking(unittest.TestCase):
    def test_all_120_cells_have_metadata_and_reversible_input(self):
        atlas = json.loads((ROOT / 'rules/universal_source_locations.json').read_text())
        cells = atlas['cells']
        seen = set()
        for day, stem in enumerate(core.STEMS):
            for month, branch in enumerate('寅卯辰巳午未申酉戌亥子丑'):
                pillars = ['甲子', core.STEMS[(month+2) % 10] + branch,
                           core.JIAZI_60[day], core.STEMS[2*day % 10] + '子']
                vector = core.encode_vector_210(pillars)
                self.assertEqual(len(vector), 210)
                self.assertEqual(core.decode_and_project_x(vector)[:2], (0, pillars + [None]*5))
                result = core.rank_all_32(pillars, k=32)
                bas = result['baseline']
                self.assertEqual(bas['primary_god'] + bas['secondary_god'], cells[stem+branch]['pair'])
                self.assertEqual({r['id'] for r in result['actions']}, set(range(32)))
                self.assertEqual(len({tuple(d['elements']) for d in result['directions']}), 32)
                seen.add(stem+branch)
        self.assertEqual(seen, set(cells))
        self.assertEqual(Counter(v['relationship'] for v in cells.values())['explicit_pair'], 25)

    def test_natal_and_current_wire_scores_and_attribution(self):
        result = rank((ROOT / 'examples/constructed.json').read_bytes())
        first, now = result['natal'], result['timeline'][0]
        self.assertEqual([first['stage'], now['stage']], [0, 2])
        self.assertEqual([r['actions'][0]['name'] for r in (first, now)], ['明庚','明癸'])
        self.assertEqual(now['directions'][0]['V'], '0.0973179061347928')
        self.assertEqual(now['auxiliary']['alternatives'], [{'elements':['土','金','水']}])
        self.assertEqual(now['classical_citations'], [])
        self.assertEqual(now['evidence_status'], 'specification_cell_only')
        self.assertEqual(result['source_mode'], 'offline_specification_only')

    def test_pre_luck_contract_and_malformed_input(self):
        request = json.loads((ROOT / 'examples/constructed.json').read_bytes())
        request['pillars'][4] = None
        self.assertEqual(rank(json.dumps(request).encode())['timeline'][0]['stage'], 1)
        request['pillars'][7] = None
        with self.assertRaises(ValueError):
            rank(json.dumps(request).encode())
        with self.assertRaises(ValueError):
            rank(b'{"schema": "a","schema": "b"}')

    def test_ties_at_k_and_joint_gain(self):
        scores = [Fraction(1,3),Fraction(1,3),Fraction(1,5)]
        ranked = core._top_k_with_ties([{'key':(v,)} for v in scores],1)
        self.assertEqual([r['rank'] for r in ranked],[1,1])
        request = json.loads((ROOT / 'examples/constructed.json').read_bytes())
        _, observations, _, _ = adapter.inputs(request)
        state = observations[0][1]
        ranked = core.rank_all_32(state, k=32)
        for row in ranked['directions']:
            ids = tuple(row['representative_ids'].values())
            total = core.evaluate_state(state, ids)['J']
            self.assertEqual(row['V'], total - ranked['baseline']['J'] - Fraction(len(ids),40))
