"""主仓只含桥接器，给 GUIGUI_RELATIONS_ROOT 指定独立研究包才跑集成用例。"""
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import dao_compute
from lundao_pair import _edges, pair_evidence


def people():
    return [dict(name='同名', gender='male', pillars='壬子 癸卯 甲寅 丙寅'.split()),
            dict(name='同名', gender='female', pillars='辛酉 丁酉 乙卯 丁亥'.split())]


class Boundary(unittest.TestCase):
    def test_hour_explanation_requires_matching_rule_and_actual_sample_count(self):
        a, b = people()
        a['pillars'].pop()
        for mode, count in (('split-zi', 12), ('other', 13)):
            line = dao_compute.day_comparison(dict(
                people=[a, b], missing_hours=['甲方'], zi_mode=mode, samples=count,
                directions=[dict(source=src, receiver=dst, day_role='劫财')
                            for src, dst in [('甲方', '乙方'), ('乙方', '甲方')]]))
            self.assertIn(f'{count}种时柱组合', line)
            self.assertNotIn('子时', line)
            self.assertIn('只计排法，不算概率', line)

    def test_half_requires_cross_chart_center_and_incomplete_natal_trio(self):
        def notes(a, b):
            return dao_compute._cross_half({'甲方': a.split(), '乙方': b.split()})

        self.assertEqual(notes('甲寅 丙寅 丁亥', '丙戌 己亥 丁亥'), [])
        self.assertEqual(notes('甲午 甲戌 丁亥', '丁亥 辛亥 丁亥'), [])
        self.assertEqual(notes('甲午 乙亥 丁亥', '丙戌 庚寅 丁亥'), [])
        timed = '甲午 乙亥 丁亥 辛亥 甲寅 丙午 庚子 己未 甲子'
        self.assertEqual(notes(timed, '丙戌 己亥 丁亥 辛亥 丙戌 丙午 庚子 己未 甲子'),
                         ['甲方年支午、乙方年支戌，午戌半合候火（中神午，未判成化）'])
        self.assertEqual(notes(timed, '丁亥 辛亥 丁亥 辛亥 丙戌 丙午 庚子 己未 甲子'), [])

    def test_repetition_keeps_other_combinations_and_clashes(self):
        repeated = [dict(name='六冲', candidate=None, at=[('甲方', x+'支', '寅'), ('乙方', y+'支', '申')])
                    for x in '年月日时' for y in '年月日']
        extra = dict(name='六合', candidate='木', at=[('甲方', '日支', '寅'), ('乙方', '时支', '亥')])
        edges = _edges(repeated + [extra])
        self.assertEqual(len(edges), 2)
        self.assertIn('乙方年/月/日支申、甲方年/月/日/时支寅六冲', edges)
        self.assertTrue(any('六合' in s for s in edges))

    @patch('lundao_pair.pair_evidence')
    def test_received_signal_is_not_a_natal_stem(self, kernel):
        a, b = people()
        flow = [None, '丙午', '庚子', '己未', '甲子']
        kernel.return_value = dict(
            people=[dict(a, id='甲方', pillars=a['pillars'] + flow),
                    dict(b, id='乙方', pillars=b['pillars'] + flow)],
            limits=[], missing_hours=[],
            directions=[dict(source='乙方', receiver='甲方', day_role='劫财',
                             channels=[dict(stem='丙', role='食神'), dict(stem='丁', role='伤官')])])
        row = dao_compute.pair(kernel.return_value['people'])['directions'][0]
        self.assertEqual(row['perspective'], '时点 乙方女日主乙→甲方男日主甲')
        self.assertEqual(len(row['source_pillars']), 4)
        self.assertEqual(row['source_pillars']['时柱丁亥']['明干'], '丁伤官')
        self.assertEqual(row['source_pillars']['时柱丁亥']['本方明干'], '丁食神')
        first, second = row['receiver_signals']
        self.assertEqual(first['来源本命同字'], '明藏均无')
        self.assertEqual(second['来源本命同字'], ['月干', '时干'])

    def test_reject_inconsistent_flow_or_oversized_pair(self):
        a, b = people()
        with self.assertRaises(ValueError):
            pair_evidence([a, b, a])
        with self.assertRaises(ValueError):
            pair_evidence([a, b], 'bad')
        b['pillars'] += [None, '丙午', '庚子', '己未', '甲子']
        with self.assertRaises(ValueError):
            pair_evidence([a, b])
        with self.assertRaises(ValueError):
            a['pillars'] += [None] * 5
            pair_evidence([a, b])

    @patch.dict(os.environ, GUIGUI_RELATIONS_ROOT='/missing-relations')
    def test_uninstalled(self):
        with self.assertRaises(RuntimeError):
            pair_evidence(people())

    def test_reject_mixed_source_and_different_observation(self):
        a, b = people()
        for other in (dict(b, birth={}), dict(b, profile=True)):
            with self.assertRaises(ValueError):
                pair_evidence([a, other])
        a['pillars'] += [None, '丙午', '庚子', '己未', '甲子']
        b['pillars'] += ['甲寅', '丙午', '庚子', '己未', '乙丑']
        with self.assertRaises(ValueError):
            pair_evidence([a, b])

    @patch('lundao_pair.Path.is_file', return_value=True)
    @patch('lundao_pair.subprocess.run')
    def test_failed_worker_is_never_treated_as_bad_user_input_or_a_reading(self, run, installed):
        for error in (subprocess.TimeoutExpired('worker', 15), OSError('unavailable')):
            run.side_effect = error
            with self.assertRaises(RuntimeError):
                pair_evidence(people())
        run.side_effect = None
        for response in (b'{', b'{}', b'null', b'{"people": [], "directions": []}'):
            run.return_value = subprocess.CompletedProcess([], 0, response)
            with self.assertRaises(RuntimeError):
                pair_evidence(people())


ROOT = Path(os.environ.get('GUIGUI_RELATIONS_ROOT', '/opt/example-app/relations'))


@unittest.skipUnless((ROOT / 'matching/study.py').exists(), '必须单独安装双人算核')
class Integration(unittest.TestCase):
    def test_app_and_regular_lab_bind_the_same_two_people_before_writing(self):
        import advisory
        import lab_store
        from test_feng_shui import FengShuiTests

        fixture = FengShuiTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        sid = lab_store.create_session(fixture.db, 'a')['session']['id']
        lab_store.update_chart(fixture.db, 'a', sid, dict(
            pillars=dict(year='甲子', month='癸酉', day='戊辰', hour='戊午')))
        payloads = []

        def model(system, data, purpose):
            if purpose == 'routing':
                return dict(route='chat', chart_request='other')
            self.assertEqual(purpose, 'answer')
            payloads.append(data)
            return dict(answer='核对完成。', source_ids=[])

        def stream(system, data, purpose, emit):
            text = model(system, data, purpose)['answer']
            emit(text)
            return text

        with patch.object(advisory, 'model_json', side_effect=model), patch('streaming.model_text', side_effect=stream):
            q = '合盘看合作\n乙方（女）辛酉 丁酉 乙卯 丁亥\n甲方（男）丙戌 庚子 己亥 甲戌'
            for i, question in enumerate((q, '改看双方的婚姻呢', '换个人合盘', '合盘的分数怎么看')):
                payloads.clear()
                app = fixture.send(question, str(i), answer_mode='renli')['message']
                lab = lab_store.send_turn(fixture.db, 'a', sid, dict(client_id=str(i), content=question))
                self.assertEqual(app['content'], lab['assistant'])
                if i == 2:
                    self.assertIn('分两行', app['content'])
                    self.assertFalse(payloads)
                    continue
                self.assertEqual(len(payloads), 2)
                if i == 3:
                    self.assertTrue(all('pair_reading' not in p for p in payloads))
                    continue
                pair = payloads[0]['pair_reading']
                self.assertEqual(pair, payloads[1]['pair_reading'])
                self.assertEqual(pair['scene'], ('team', 'partners')[i])
                self.assertEqual([(p['id'], p['pillars'][2]) for p in pair['people']],
                                 [('甲方', '己亥'), ('乙方', '乙卯')])
                self.assertIn('以乙方日主乙看甲方日干己，是偏财', app['content'])
                self.assertIn('以甲方日主己看乙方日干乙，是七杀', app['content'])
                self.assertTrue(all('按输入顺序' not in p['instruction'] for p in payloads))

    def test_asymmetric_roles_missing_hour_and_same_chart(self):
        a = dict(pillars='丙戌 庚子 己亥 甲戌'.split())
        b = people()[1]
        for cols in (4, 3):
            first = dict(a, pillars=a['pillars'][:cols])
            raw = dao_compute.pair([first, b])
            reversed_pair = dao_compute.pair([b, first])
            opening = '以乙方日主乙看甲方日干己，是偏财。反过来，以甲方日主己看乙方日干乙，是七杀。'
            if cols == 4:
                self.assertEqual(dao_compute.day_comparison(raw), opening)
            else:
                self.assertTrue(dao_compute.day_comparison(raw).startswith(opening))
            for report, side in ((raw, '甲方'), (reversed_pair, '乙方')):
                if cols == 3:
                    line = dao_compute.day_comparison(report)
                    self.assertIn(side + '时辰不详', line)
                    self.assertIn('13种时柱组合', line)
                    self.assertIn('子时分早晚', line)
                    self.assertIn('只计排法，不算概率', line)
                source = next(d for d in report['directions'] if d['source'] == side)
                other = next(d for d in report['directions'] if d['receiver'] == side)
                self.assertEqual((source['day_role'], other['day_role']), ('偏财', '七杀'))
                self.assertEqual(source['source_pillars']['日柱己亥']['明干'], '己偏财')
                self.assertEqual(other['source_pillars']['日柱乙卯']['明干'], '乙七杀')
                self.assertEqual(len(source['source_pillars']), cols)
            key = 'fit' if cols == 4 else 'fit_range'
            self.assertEqual([d[key] for d in raw['directions']], [d[key] for d in reversed_pair['directions'][::-1]])
        same = dao_compute.pair([a, a])
        left, right = same['directions']
        self.assertEqual(left['day_role'], '比肩')
        self.assertEqual(left['fit'], right['fit'])
        self.assertNotEqual(left['source'], right['source'])
        self.assertEqual(same, dao_compute.pair([a, a]))

    def test_both_zi_hours_are_admitted_but_not_an_unrelated_stem(self):
        a, b = people()
        for hour in ('甲子', '丙子'):
            a['pillars'][-1] = hour
            report = pair_evidence([a, b])
            self.assertEqual(report['people'][0]['pillars'][-1], hour)
        a['pillars'][-1] = '戊子'
        with self.assertRaisesRegex(ValueError, '五鼠'):
            pair_evidence([a, b])

    def test_conditional_ranges_and_known_positions_survive_two_missing_hours(self):
        import dao_context
        a, b = '壬子 癸卯 甲寅', '甲戌 庚午 戊午'
        result = pair_evidence([dict(pillars=s.split()) for s in (a, b)])
        self.assertEqual(result['samples'], 169)
        # The separate maxima occur at different hour pairs. Neither is a joint verdict.
        vals = {d['receiver']: d['fit_range'] for d in result['directions']}
        self.assertAlmostEqual(vals['甲方']['high'], .04212768)
        self.assertAlmostEqual(vals['乙方']['high'], .05160740)
        self.assertTrue(all(row['signs'] == [-1, 1] for row in vals.values()))
        self.assertIn('乙方月/日支午、甲方年支子六冲', result['relations'])
        self.assertIn('乙方月/日支午、乙方年支戌、甲方日支寅三合（候选火）', result['relations'])
        pair = dao_context.comparison(f'合盘。甲方{a}，乙方{b}', [], None)
        self.assertEqual(pair['relations'], result['relations'])
        line = pair['day_comparison']
        self.assertIn('固定三柱', line)
        self.assertIn('子时分早晚', line)
        self.assertIn('每人13种，两两搭配共169种时柱组合', line)
        self.assertIn('只计排法，不算概率', line)
        self.assertIn('出生记录', line)
        import feng_shui
        self.assertLessEqual(len(line), feng_shui.SHORT_LIMIT)
        for direction in pair['directions']:
            self.assertEqual(len(direction['source_pillars']), 3)
            self.assertTrue({'fit', 'fit_range', 'reading', 'label'}.isdisjoint(direction))

    def test_cross_half_coexists_with_clash_outside_scoring(self):
        a = dict(pillars='丙戌 庚子 己亥 甲戌'.split())
        b = dict(pillars='甲子 癸酉 戊辰 戊午'.split())
        for rows, positions in (([a, b], '甲方年/时支戌、乙方时支午'),
                                ([b, a], '甲方时支午、乙方年/时支戌')):
            raw = pair_evidence(rows)
            result = dao_compute.pair(rows)
            fire = [s for s in result['cross_half'] if '午戌' in s]
            self.assertEqual(fire, [positions + '，午戌半合候火（中神午，未判成化）'])
            self.assertTrue(any('辰' in s and '戌' in s and '六冲' in s for s in result['relations']))
            for key in ('relations', 'relation_count'):
                self.assertEqual(result[key], raw[key])
            self.assertEqual([d['fit'] for d in result['directions']], [d['fit'] for d in raw['directions']])

    def test_role_ownership_survives_reversal_and_gender_swap(self):
        a, b = people()
        for rows, label in (([a, b], '甲方男日主甲→乙方女日主乙'),
                            ([b, a], '乙方男日主甲→甲方女日主乙'),
                            ([dict(a, gender='female'), dict(b, gender='male')], '甲方女日主甲→乙方男日主乙')):
            report = dao_compute.pair(rows, 'team')
            row = next(d for d in report['directions'] if d['perspective'] == '本命 ' + label)
            self.assertEqual(row['source_pillars']['时柱丙寅']['明干'], '丙伤官')
            self.assertEqual(row['source_pillars']['时柱丙寅']['本方明干'], '丙食神')
            self.assertAlmostEqual(row['fit'], .0408584138)

    def test_both_directions_against_full_study(self):
        a, b = people()
        report = pair_evidence([a, b], 'partners')
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['model'], 'GX-Relations-3.0-lab')
        self.assertEqual(report['tradition']['status'], 'miss')
        self.assertTrue(any('六冲' in item for item in report['relations']))
        self.assertEqual(len(report['directions']), 2)
        vals = {d['receiver']: d for d in report['directions']}
        self.assertAlmostEqual(vals['甲方']['fit'], .0024869561)
        self.assertAlmostEqual(vals['乙方']['fit'], .0408584138)
        self.assertIn('敏感', vals['甲方']['label'])
        for d in vals.values():
            self.assertEqual(d['fit'], min(d['delta'], d['rotation']))
            self.assertIn('plans', d['supply'])
            self.assertAlmostEqual(sum(d['by_pillar'].values()), d['fit'], places=6)
            if (ROOT / 'reading.json').is_file():
                self.assertEqual(set(d['reading']), {'candidate', 'base7', 'prior39'})
        self.assertLess(len(json.dumps(report, ensure_ascii=False)), 4600)
        rev = pair_evidence([b, a], 'team')
        self.assertNotIn('tradition', rev)
        for d in rev['directions']:
            self.assertNotIn('reading', d)
            self.assertEqual(d['fit'], vals[d['source']]['fit'])

    def test_unknown_hour(self):
        a, b = people()
        a['pillars'][3] = ''
        result = dao_compute.pair([a, b], 'partners')
        self.assertEqual(result['status'], 'pending_hour')
        self.assertEqual(result['samples'], 13)
        self.assertEqual(result['cross_half'], ['甲方月支卯、乙方时支亥，亥卯半合候木（中神卯，未判成化）'])
        self.assertEqual(result['tradition']['reason'], 'hour')
        d = next(x for x in result['directions'] if x['receiver'] == '甲方')
        self.assertEqual(d['fit_range']['signs'], [-1, 1])
        self.assertNotIn('fit', d)
        other = next(x for x in result['directions'] if x['source'] == '甲方')
        self.assertEqual(list(other['source_pillars']), ['年柱壬子', '月柱癸卯', '日柱甲寅'])
        self.assertNotIn('receiver_signals', other)
        b['pillars'].pop()
        result = pair_evidence([a, b])
        self.assertEqual(result['samples'], 169)
        self.assertTrue(result['relations'])
        self.assertNotIn('时', ''.join(result['relations']))

    def test_unknown_luck_cycle_keeps_flow_and_cross_chart_stems(self):
        flow = [None, '丙午', '庚子', '己未', '甲子']
        a = dict(pillars='丙戌 庚子 己亥 癸酉'.split()+flow)
        b = dict(pillars='甲子 癸酉 戊辰 戊午'.split()+flow)
        result = pair_evidence([a, b], 'partners')
        self.assertEqual(result['tradition']['reason'], 'gender')
        self.assertEqual(result['people'][0]['pillars'][4:], flow)
        self.assertTrue(any('五合（候选土）' in s for s in result['relations']))
        for d in result['directions']:
            self.assertNotIn('specificity', d)
            self.assertNotIn('reading', d)
        a['pillars'][4] = '乙未'
        b['pillars'][4] = '戊午'
        self.assertNotEqual(result['directions'], pair_evidence([a, b], 'partners')['directions'])

    def test_illegal_month(self):
        a, b = people()
        a['pillars'][1] = '乙卯'
        with self.assertRaisesRegex(ValueError, '五虎'):
            pair_evidence([a, b])


if __name__ == '__main__':
    unittest.main()
