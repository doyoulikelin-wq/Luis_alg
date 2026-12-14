"""End-to-end tests for synthetic dyads, unknown hours and contact history."""
from copy import deepcopy
from itertools import permutations
import json
from math import fsum
from pathlib import Path
import unittest

from matching import analyze
from matching.charts import Chart
from matching.dynamics import Network, Structure, weights

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def example(name):
    return json.loads((EXAMPLES / (name+'.json')).read_text())


def people(*charts):
    return [dict(id=chr(65+i), pillars=c.split()) for i, c in enumerate(charts)]


class PairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.req = example('pair')
        cls.result = analyze(cls.req)
        cls.pair = cls.result['pairs'][0]

    def test_default_dyad_is_group_and_permutation_invariant(self):
        other = deepcopy(self.req)
        other['people'].reverse()
        self.assertEqual(analyze(other), self.result)
        self.assertEqual(self.result['group']['triples'], [])
        self.assertEqual(self.pair['rank'], 1)
        for d in self.pair['directions']:
            g = self.result['group']['people'][d['receiver']]
            self.assertEqual(d['signal'], g['signal'])
            self.assertEqual(d['fit'], g['fit'])
            self.assertAlmostEqual(fsum(d['by_pillar'].values()),d['fit'],places=12)
            self.assertAlmostEqual(fsum(d['terms'].values()), d['fit'], places=12)
            self.assertAlmostEqual(d['fit'],d['delta']-max(0.,d['rotation_delta']))
            self.assertLessEqual(d['weight_bounds'][0],d['fit'])
            self.assertGreaterEqual(d['weight_bounds'][1],d['fit'])
        json.dumps(self.result,allow_nan=False)

    def test_shapley_matches_all_24_entry_orders(self):
        charts = {p['id']:Chart(p['id'],p['pillars']) for p in self.req['people']}
        net = Network(Structure(charts), weights(charts))
        x, _ = net.equilibrium(1/9)
        for d in self.pair['directions']:
            j, i = d['source'], d['receiver']
            ch = net.channels[j,i]
            totals = [0.] * 4
            for order in permutations(range(4)):
                v = [0.]*10
                old = 0.
                for slot in order:
                    v = [a+b for a,b in zip(v,ch.pillars[slot])]
                    y = [(z+fsum(v)*t)/(9*(1+fsum(x[j]))) for z,t in zip(v,x[j])]
                    value = charts[i].fit(y)
                    totals[slot] += (value-old)/24
                    old = value
            for n, name in enumerate('年月日时'):
                self.assertAlmostEqual(totals[n],d['by_pillar'][name],places=12)

    def test_gender_and_scene_change_evidence_only(self):
        revised = deepcopy(self.req)
        revised['people'][0]['gender'] = 'unknown'
        r = analyze(revised)
        self.assertEqual(r['pairs'][0]['marriage']['status'],'unknown')
        self.assertNotEqual(self.pair['marriage']['status'],'unknown')
        self.assertEqual(r['pairs'][0]['directions'],self.pair['directions'])
        self.assertEqual(r['group'],self.result['group'])
        changed = analyze(dict(self.req, scene='team'))
        self.assertEqual(changed['group'], self.result['group'])
        self.assertEqual(changed['pairs'][0]['marriage']['status'],'not_applicable')

    def test_distinct_roles_for_native_and_cross_person(self):
        r = analyze(example('sweep'))['pairs'][0]
        by_id = {d['receiver']:d for d in r['directions']}
        self.assertEqual(by_id['A']['day_role'],'偏财')
        self.assertEqual(by_id['B']['day_role'],'七杀')
        for i, d in by_id.items():
            day = next(v for v in d['roles'] if v['at']=='日干')
            self.assertEqual(day['native'],'日主')
            self.assertEqual(day['seen_as'],d['day_role'])
        lo, hi = r['sweep']['reversals']['A'][0]
        self.assertTrue(.20090 < lo < hi < .20092)
        self.assertGreater(by_id['A']['delta'],0)
        self.assertLess(by_id['A']['fit'],0)

    def test_known_zero_and_no_need_have_different_meanings(self):
        a = Chart('A','丙申 己亥 己酉 乙亥'.split())
        b = Chart('B','癸酉 戊午 己亥 癸酉'.split())
        c = Chart('C','癸巳 乙卯 己卯 丙寅'.split())
        self.assertEqual(a.supply_from(b)['status'],'known_zero')
        self.assertEqual(c.supply_from(b)['status'],'no_additional_need')
        for d in self.pair['directions']:
            self.assertEqual(d['supply']['status'],'covered')
            for plan in d['supply']['plans']:
                for route in plan['routes']:
                    self.assertEqual(len(set(v[0] for v in route)),len(plan['elements']))
                    self.assertEqual([v[2] for v in route],plan['elements'])

    def test_missing_hour_keeps_opposite_scenarios(self):
        req = dict(people=people('甲辰 壬申 甲申','戊戌 庚申 己巳'),budget=.25)
        r = analyze(req)
        self.assertEqual(r['status'],'pending_hour')
        self.assertIsNone(r['group'])
        p = r['pairs'][0]
        self.assertEqual(len(p['samples']),169)
        self.assertNotIn('rank',p)
        self.assertEqual(p['ranges']['A']['signs'],[-1,1])
        actual = next(s for s in p['samples'] if s['hours']==['庚午','庚午'])
        for person in req['people']:
            person['pillars'].append('庚午')
        complete = analyze(req)['pairs'][0]
        self.assertEqual(actual['fit'],{d['receiver']:d['fit'] for d in complete['directions']})
        req['people'][0]['pillars'].pop()
        self.assertEqual(len(analyze(dict(req, zi_mode='zi23'))['pairs'][0]['samples']),12)

    def test_hour_mode_rejects_inconsistent_natal_and_flow(self):
        bad = '甲子 丙寅 甲子 丙子'
        good = '甲子 丙寅 甲子 甲子'
        raw = people(bad,good)
        self.assertEqual(analyze(dict(people=raw))['status'],'complete')
        with self.assertRaisesRegex(ValueError,'zi23'):
            analyze(dict(people=raw,zi_mode='zi23'))
        layers = {'A':[None,*bad.split()], 'B':[None,*good.split()]}
        with self.assertRaisesRegex(ValueError,'zi23'):
            analyze(dict(people=people(good,good),zi_mode='zi23',timeline=[dict(rounds=1,layers=layers)]))

    def test_invalid_input_does_not_default_to_another_scenario(self):
        cases = [dict(budget=x) for x in (-1,.251,True,float('nan'))]
        cases += [dict(contacts=c) for c in (None,[['甲方','乙方',1]]*2,[['乙方','乙方',1]],
                    [['陌生人','乙方',1]],[['甲方','乙方',float('inf')]])]
        cases += [dict(people=[self.req['people'][0]]*2),dict(people=people('甲子 甲寅 甲子','甲子 丙寅 甲子')),
                  dict(people=people('甲子 丙寅 甲子','甲子 丙寅 甲子'),timeline='误填'),
                  dict(timeline=[dict(rounds=2,layers={})]),dict(timeline=[dict(rounds=-1)])]
        for changed in cases:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                analyze(self.req | changed)


class GroupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.req = example('team')
        cls.team = analyze(cls.req)

    def test_frame_memory_and_exact_decay_on_disconnect(self):
        frames = self.team['timeline']
        for last, nxt in zip(frames, frames[1:]):
            self.assertEqual(last['end'],nxt['start'])
        self.assertEqual(fsum(frames[0]['end']['C']),0.)
        self.assertGreater(fsum(frames[1]['end']['C']),0.)
        self.assertIsNone(frames[2]['pillars']['C'][4])
        cut = frames[-1]
        for i in cut['weights']:
            self.assertEqual(cut['end'][i],tuple(v/1024 for v in cut['start'][i]))
            self.assertEqual(cut['equilibrium'][i],0.)

    def test_ranking_and_isolated_pairs_are_independent_of_contacts(self):
        by_pair = {tuple(p['ids']):p for p in self.team['pairs']}
        self.assertEqual(by_pair['A','C']['rank'],1)
        self.assertEqual(by_pair['B','C']['summary']['pattern'],'方向相反')
        empty = analyze(dict(self.req,contacts=[],timeline=[]))
        self.assertEqual(empty['pairs'],self.team['pairs'])
        self.assertEqual(empty['group']['mean_fit'],0.)
        self.assertEqual(empty['group']['triples'],[])
        self.assertTrue(self.team['group']['joint_channels'])

    def test_same_chart_different_people_tie_and_zero_budget(self):
        p = self.req['people'][0]
        r = analyze(dict(people=[dict(p,id=i) for i in 'ZYX'], budget=0))
        self.assertEqual([s['rank'] for s in r['pairs']], [1,1,1])
        for s in r['pairs']:
            for d in s['directions']:
                self.assertEqual(d['fit'],0.)
                self.assertEqual(d['delta'],0.)
                self.assertEqual(d['added_mass'],0.)
        self.assertEqual(r['group']['min_fit'],0.)

    def test_calendar_observation_matches_supplied_nine_slot_snapshot(self):
        a = analyze(example('calendar'))
        left, right = a['timeline']
        self.assertEqual([left['pillars']['A'][5],right['pillars']['A'][5]],['乙巳','丙午'])
        self.assertNotEqual(left['pillars']['A'][4],left['pillars']['B'][4])
        self.assertEqual(left['end'],right['start'])
        snapshot = analyze(dict(people=[dict(id=i,pillars=list(v)) for i,v in right['pillars'].items()]))
        for i in right['equilibrium']:
            self.assertEqual(right['equilibrium'][i],snapshot['group']['people'][i]['fit'])
