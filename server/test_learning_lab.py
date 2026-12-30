"""Evaluate the evaluator with controlled synthetic decisions, independent of policy accuracy."""
import contextlib
import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import learning_lab as lab


def sample(key, **fields):
    return dict(id=key, question='样本-' + key, expect={'action': 'chat'}) | fields


def result(action):
    return dict(actual={'action': action}, output='合成结果',
                trace=[dict(step='读取', detail='合成输入'), dict(step='返回', detail=action)])


class LearningLab(unittest.TestCase):
    def setUp(self):
        modules = {'learning_' + axis: SimpleNamespace(
            __file__=__file__, CASES=[], BASELINE='合成旧版', CHANGE='合成新版', METRIC='逐字段匹配',
            run=lambda case, version: result('chat')) for axis in lab.AXES}
        self.intent = modules['learning_intent']
        self.intent.CASES = [sample('a')]
        fake = patch.dict(sys.modules, modules)
        fake.start()
        self.addCleanup(fake.stop)

    def test_both_versions_receive_only_identical_independent_inputs(self):
        calls = []

        def mutate(case, version):
            calls.append((version, copy.deepcopy(case)))
            case['history'].append('仅本次可见')
            case['context']['facts']['对象'] = '乙'
            return result('chat')

        self.intent.run = mutate
        self.intent.CASES = []
        data = dict(question='他呢？', history=['说说甲。', '好的。'], context={'facts': {'对象': '甲'}})
        rule = dict(label='合成检查', requires=['合成结果'])
        raw = sample('hidden', check=rule, **copy.deepcopy(data))
        row, = lab.run({'holdout': {'intent': [raw]}})['cases']
        self.assertEqual(calls, [(0, data), (1, data)])
        self.assertEqual(row['split'], 'holdout')
        self.assertIs(row['after']['contentPass'], True)
        self.assertEqual({key: row[key] for key in data}, data)
        self.assertEqual(raw, sample('hidden', check=rule, **data))

    def test_archived_baseline_keeps_service_changes_out_of_old_results(self):
        original = lab.run()
        archived = {axis: copy.copy(sys.modules['learning_' + axis]) for axis in lab.AXES}
        self.intent.run = lambda case, version: result('pair')
        with self.assertRaisesRegex(ValueError, '基线已变'):
            lab.run(previous=original)
        trial = lab.run(previous=original, baseline_policies=archived)
        row, = trial['cases']
        self.assertEqual(row['before']['actual'], {'action': 'chat'})
        self.assertEqual(row['after']['actual'], {'action': 'pair'})
        self.assertEqual(row['versions']['r1'], original['cases'][0]['after'])

    def test_nested_evidence_order_survives_report_round_trip(self):
        calls = []

        def observe(case, version):
            evidence = case['context']['evidence']
            calls.append((version, list(evidence), [list(row.items()) for row in evidence['records']]))
            return result('chat')

        self.intent.run = observe
        evidence = {'source': '合成', 'records': [{'value': 2, 'id': 'z'}, {'value': 1, 'id': 'a'}]}
        self.intent.CASES = [sample('order', context={'evidence': evidence})]
        first = lab.run()
        saved = json.loads(lab.encode(first))
        self.intent.CASES = saved['cases']
        replay, = lab.run(previous=saved)['cases']
        self.assertEqual(replay['inputHash'], first['cases'][0]['inputHash'])
        records = [[('id', 'z'), ('value', 2)], [('id', 'a'), ('value', 1)]]
        self.assertEqual(calls, [(v, ['records', 'source'], records) for v in (0, 1, 0, 1)])

    def test_content_regression_blocks_selection_despite_action_gain(self):
        self.intent.CASES = [sample(k) for k in 'abcd']
        rule = dict(label='核对时间和工具证据', requires=['明天', '下午'], excludes=['今天', '上午'],
                    evidence={'verified': True})
        seen = []

        def decide(case, version):
            seen.append(set(case))
            key = case['question'][-1]
            value = result('pair' if key == 'd' and not version else 'chat')
            value.update(output='明天下午', evidence={'verified': True})
            if version:
                if key == 'a':
                    value['output'] = '明天'
                elif key == 'b':
                    value['output'] = '明天下午，或今天'
                elif key == 'c':
                    value['evidence'] = {'verified': 1}
            return value

        self.intent.run = decide
        report = lab.run(checks={k: rule for k in 'abcd'})
        self.assertEqual(seen, [{'question', 'context', 'history'}] * 8)
        self.assertEqual(report['summary'], dict(fixed=['d'], failed=[], errors=[], regressions=[]))
        self.assertEqual(report['rounds'][-1]['counts']['intent'], dict(passed=4, total=4))
        self.assertTrue(all(c['before']['contentPass'] for c in report['cases']))
        self.assertEqual([c['after']['contentPass'] for c in report['cases']], [False, False, False, True])
        self.assertIn('基线', next(a['assessment'] for a in report['axes'] if a['id'] == 'intent'))
        self.assertCountEqual([e['caseId'] for e in report['events'] if 'caseId' in e and e['status'] == 'review'],
                              ['a', 'b', 'c'])
        self.assertEqual(report['events'][-1]['status'], 'review')
        lab.check_record(report)

    def test_content_rules_are_sealed_and_cannot_be_overridden(self):
        rule = dict(label='核对结果', requires=['合成结果'])
        pack = {'feedback': {'intent': [sample('b')]}, 'holdout': {'intent': [sample('c')]}}
        old = lab.run(pack)
        released = {'feedback': pack['feedback'], 'reviewed': pack['holdout']}
        report = lab.run(released, checks={'b': rule}, previous=old)
        self.assertNotEqual(report['dataset'], old['dataset'])
        row = next(r for r in report['cases'] if r['id'] == 'b')
        self.assertIs(row['after']['contentPass'], True)
        self.assertNotIn('contentPass', row['versions']['r1'])
        lab.check_record(report)
        for side, change in [('before', {'contentPass': False}), ('after', {'output': '与规则不符'}),
                             ('check', {'requires': ['合成']})]:
            altered = copy.deepcopy(report)
            next(r for r in altered['cases'] if r['id'] == 'b')[side].update(change)
            with self.subTest(side=side), self.assertRaises(ValueError):
                lab.check_record(altered)
        self.intent.CASES = [sample('a', check=rule)]
        for checks in ({'a': rule}, {'c': rule}, {'unknown': rule}, {'b': {'label': '空规则'}},
                       {'b': rule | {'requires': '错误类型'}}, {'b': rule | {'expect': {}}}):
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                lab.run(pack, checks=checks)

    def test_public_case_cannot_replace_an_independent_check(self):
        fixed = dict(label='核对面试日期', requires=['周四'])
        with patch.dict(lab.PUBLIC_CHECKS, {'a': fixed}):
            report = lab.run()
            self.assertIs(report['cases'][0]['after']['contentPass'], False)
            lab.check_record(json.loads(json.dumps(report)))
            self.intent.CASES = [sample('a', check=fixed | {'requires': ['合成结果']})]
            with self.assertRaises(ValueError):
                lab.run()

    def test_historical_content_result_cannot_be_forged_or_reused_under_new_rules(self):
        checks = {'a': dict(label='核实日期', requires=['明天'])}
        first = lab.run(checks=checks)
        second = lab.run(checks=checks, previous=first)
        lab.check_record(second)
        saved = json.loads(json.dumps(second))
        historical = saved['cases'][0]['versions']['r1']
        self.assertIs(historical['contentPass'], False)
        historical['contentPass'] = True
        with self.assertRaises(ValueError):
            lab.check_record(saved)
        changed = lab.run(previous=second, checks={'a': dict(label='核实结果', requires=['合成结果'])})
        row, = changed['cases']
        self.assertIs(row['after']['contentPass'], True)
        self.assertEqual(set(row['versions']), {'r1', 'r2'})
        for observation in row['versions'].values():
            self.assertIs(observation['pass'], True)
            self.assertNotIn('contentPass', observation)
        lab.check_record(changed)

    def test_regressions_and_failures_count_even_when_total_hits_rise(self):
        self.intent.CASES = [sample(key) for key in ('fix1', 'fix2', 'lost', 'wrong', 'same')]

        def decide(case, version):
            correct = (('样本-lost', '样本-same'), ('样本-fix1', '样本-fix2', '样本-same'))
            return result('chat' if case['question'] in correct[version] else 'pair')

        self.intent.run = decide
        report = lab.run()
        self.assertEqual([r['counts']['intent'] for r in report['rounds']],
                         [dict(passed=2, total=5), dict(passed=3, total=5)])
        self.assertEqual(report['summary'], dict(fixed=['fix1', 'fix2'], regressions=['lost'],
                                                failed=['lost', 'wrong'], errors=[]))
        axis = next(a for a in report['axes'] if a['id'] == 'intent')
        self.assertIn('基线', axis['assessment'])

    def test_exception_and_invalid_result_stay_in_denominator(self):
        def broken(case, version):
            if version == 0:
                return result('chat')
            if case['question'] == '样本-a':
                raise RuntimeError('测试内部细节不应出现在报告')
            if case['question'] == '样本-b':
                return result('chat') | {'error': 'ReturnError'}
            return result('chat') | {'trace': []}

        self.intent.run = broken
        self.intent.CASES.extend([sample('b'), sample('c')])
        report = lab.run()
        self.assertEqual(report['rounds'][-1]['counts']['intent'], dict(passed=0, total=3))
        for key in ('errors', 'regressions', 'failed'):
            self.assertEqual(report['summary'][key], ['a', 'b', 'c'])
        lab.check_record(report)
        self.assertNotIn('测试内部细节', json.dumps(report, ensure_ascii=False))
        for row in report['cases']:
            self.assertIs(row['after']['pass'], False)
            self.assertTrue(row['after']['error'])
        self.assertTrue(any(e.get('axis') == 'intent' and e['status'] == 'error' for e in report['events']))

    def test_probe_without_target_is_unscored(self):
        probe = dict(axis='intent', question='你好')
        unscored = lab.run(probe, probe=True)
        row, = unscored['cases']
        self.assertEqual(row['split'], 'probe')
        for r, key in zip(unscored['rounds'], ('before', 'after')):
            self.assertIsNone(row[key]['pass'])
            self.assertEqual(r['counts']['intent'], dict(passed=0, total=0))
        labeled = lab.run(probe | {'expect': {'action': 'pair'}}, probe=True)
        self.assertEqual(labeled['cases'][0]['inputHash'], row['inputHash'])
        self.assertNotEqual(labeled['dataset'], unscored['dataset'])
        self.assertEqual(labeled['rounds'][-1]['counts']['intent'], dict(passed=0, total=1))

    def test_holdout_seal_covers_exact_bytes_and_duplicates_cannot_rescore(self):
        with tempfile.TemporaryDirectory() as root:
            questions = Path(root) / 'questions.json'
            manifest = Path(root) / 'manifest.json'
            data = {'intent': [sample('b')]}
            raw = json.dumps(data, ensure_ascii=False).encode()
            questions.write_bytes(raw)
            manifest.write_text(json.dumps({'sha256': hashlib.sha256(raw).hexdigest()}))
            self.assertEqual(lab.read_holdout(questions, manifest), data)
            questions.write_bytes(raw + b'\n')
            with self.assertRaises(ValueError):
                lab.read_holdout(questions, manifest)
        for other in (sample('a', question='另一问'), sample('b', question='样本-a', expect={'action': 'pair'}),
                      sample('b', expect={'action': 'unknown'}), sample('b', expect={})):
            with self.subTest(other=other), self.assertRaises(ValueError):
                lab.run({'holdout': {'intent': [other]}})

    def test_families_require_all_three_questions_and_hide_their_roles(self):
        batch = {'intent': [sample('base'), sample('another'), sample('counter', expect={'action': 'pair'})]}
        group = dict(axis='intent', family='对象', reason='换说法，再换当事人',
                     base='base', variant='another', contrast='counter')
        seen = []

        def decide(case, version):
            seen.append(set(case))
            return result('pair' if version and case['question'].endswith('counter') else 'chat')

        self.intent.run = decide
        with tempfile.TemporaryDirectory() as root:
            questions, groups, manifest = (Path(root) / name for name in ('data.json', 'groups.json', 'manifest.json'))
            questions.write_text(lab.encode(batch))
            groups.write_text(lab.encode([group]))
            manifest.write_text(lab.encode(dict(sha256=lab.digest(batch), groupsSha256=lab.digest([group]))))
            args = ['learning_lab.py', '--holdout', str(questions)]
            with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()) as out:
                lab.main()
            groups.write_text(lab.encode([group | {'reason': '更改分组说明'}]))
            with self.assertRaisesRegex(ValueError, '变式分组'):
                lab.read_holdout(questions, manifest, with_groups=True)
        report = json.loads(out.getvalue())
        lab.check_record(report)
        self.assertEqual(report['groups'], [group])
        self.assertEqual(seen, [{'question', 'history', 'context'}] * 8)
        self.assertTrue(any('改前通过 0 组，本轮通过 1 组' in e['detail'] for e in report['events']))
        report['groups'][0]['reason'] = '事后改变说明'
        with self.assertRaises(ValueError):
            lab.check_record(report)
        for wrong in (dict(axis='tools'), dict(base='a'), dict(contrast='another'),
                      dict(contrast='base', base='counter')):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                lab.run({'holdout': batch}, groups=[group | wrong])
        batch['intent'].append(sample('unmatched'))
        with self.assertRaisesRegex(ValueError, '未归组'):
            lab.run({'holdout': batch}, groups=[group])

    def test_exposed_holdout_cannot_be_renamed_or_counted_as_fresh(self):
        original = sample('seen')
        sealed = {'intent': [original]}
        first = lab.run({'holdout': sealed})
        with self.assertRaises(ValueError):
            lab.run({'holdout': sealed}, previous=first)
        renamed = original | {'id': 'renamed', 'expect': {'action': 'pair'}}
        with self.assertRaises(ValueError):
            lab.run({'holdout': {'intent': [renamed]}}, previous=first, common_only=True)
        with self.assertRaises(ValueError):
            lab.run({'feedback': sealed}, previous=first)
        with self.assertRaises(ValueError):
            lab.run({'reviewed': sealed, 'holdout': {'intent': [renamed]}})

    def test_omitted_holdout_stays_exposed_after_a_gap_and_rename(self):
        original = sample('seen')
        first = lab.run({'holdout': {'intent': [original]}})
        middle = json.loads(json.dumps(lab.run(previous=first, common_only=True)))
        self.assertNotIn('seen', [row['id'] for row in middle['cases']])
        renamed = original | {'id': 'new'}
        with self.assertRaises(ValueError):
            lab.run({'holdout': {'intent': [renamed]}}, previous=middle, common_only=True)

        valid = lab.run({'reviewed': {'intent': [original]}, 'holdout': {'intent': [sample('new')]}},
                        previous=middle, common_only=True)
        rows = {row['id']: row for row in valid['cases']}
        self.assertEqual(rows['seen']['split'], 'reviewed')
        self.assertEqual(rows['new']['split'], 'holdout')
        self.assertIn(rows['seen']['inputHash'], valid['priorInputs'])
        self.assertNotIn(rows['new']['inputHash'], valid['priorInputs'])
        lab.check_record(valid)

    def test_cli_reviewed_and_fresh_batches_keep_separate_scores_and_history(self):
        old = {'intent': [sample('seen')]}
        fresh = {'intent': [sample('fresh', expect={'action': 'pair'})]}
        first = lab.run({'holdout': old})
        with tempfile.TemporaryDirectory() as root:
            prior = Path(root) / 'prior.json'
            prior.write_text(json.dumps(first))
            args = ['learning_lab.py', '--previous', str(prior)]
            for split, batch in [('reviewed', old), ('holdout', fresh)]:
                folder = Path(root) / split
                folder.mkdir()
                raw = json.dumps(batch).encode()
                (folder / 'data.json').write_bytes(raw)
                (folder / 'manifest.json').write_text(json.dumps({'sha256': hashlib.sha256(raw).hexdigest()}))
                args.extend(['--' + split, str(folder / 'data.json')])
            with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()) as out:
                lab.main()
            report = json.loads(out.getvalue())
        rows = {c['id']: c for c in report['cases']}
        self.assertEqual({key: c['split'] for key, c in rows.items()}, {'a': 'dev', 'seen': 'reviewed', 'fresh': 'holdout'})
        self.assertEqual(rows['seen']['versions']['r1'], first['cases'][-1]['after'])
        self.assertIs(rows['seen']['after']['pass'], True)
        self.assertIs(rows['fresh']['after']['pass'], False)
        self.assertNotIn('r1', rows['fresh'].get('versions', {}))
        self.assertEqual(report['summary']['failed'], ['fresh'])
        self.assertEqual([r['counts']['intent'] for r in report['rounds']],
                         [dict(passed=2, total=3), dict(passed=2, total=2), dict(passed=2, total=3)])
        lab.check_record(report)

    def test_holdout_replay_is_checked_separately_from_original_observations(self):
        first = lab.run()
        old = copy.copy(self.intent)
        self.intent.__file__ = lab.__file__  # Distinct source fingerprint for the second fake policy.
        self.intent.run = lambda case, version: result('pair' if version and case['question'] == '新题' else 'chat')
        fresh = sample('new', question='新题', expect={'action': 'pair'})
        report = lab.run({'holdout': {'intent': [fresh]}}, previous=first)
        report['replay'] = dict(at=report['createdAt'], split='holdout',
                                versions=dict(r1=first['candidate'], r2=report['candidate']))
        row = report['cases'][-1]
        row['replay'] = {'r1': lab.execute(old, row, 1)}
        saved = json.loads(lab.encode(report))
        lab.check_record(saved)
        dev, new = saved['cases']
        self.assertEqual(dev['versions']['r1'], first['cases'][0]['after'])
        self.assertNotIn('r1', new.get('versions', {}))
        self.assertIs(new['replay']['r1']['pass'], False)
        self.assertIs(new['after']['pass'], True)

        for change in ('score', 'version', 'dev', 'history', 'history_only'):
            altered = copy.deepcopy(saved)
            dev, new = altered['cases']
            if change == 'score':
                new['replay']['r1']['pass'] = True
            elif change == 'version':
                altered['replay']['versions']['r1'] = report['candidate']
            elif change in ('history', 'history_only'):
                new['versions'] = new['replay']
                altered['rounds'][1]['counts'] = lab.counts(altered['cases'], 'r1')
                if change == 'history_only':
                    del new['replay'], altered['replay']
            else:
                dev['replay'] = {'r1': dev['versions']['r1']}
            with self.subTest(change=change), self.assertRaises(ValueError):
                lab.check_record(altered)

    def test_same_question_on_two_axes_keeps_feedback_and_scores_separate(self):
        sys.modules['learning_voice'].run = lambda case, version: result('chat') | {'actual': {'decision': 'keep'}}
        pair = {'intent': [sample('route', question='能再说一次吗？')],
                'voice': [sample('style', question='能再说一次吗？', expect={'decision': 'revise'})]}
        old = lab.run({'holdout': pair})
        hashes = {r['id']: r['inputHash'] for r in old['cases']}
        self.assertNotEqual(hashes['route'], hashes['style'])
        item = dict(id='style', inputHash=hashes['style'], vote='issue', note='表达未改写')
        marks = dict(schema=1, runId=old['runId'], candidate=old['candidate'], items=[item])
        reviewed = lab.run({'reviewed': pair}, previous=old, feedback=marks)
        self.assertEqual([m['id'] for m in reviewed['reviews']], ['style'])
        self.assertEqual(reviewed['summary']['failed'], ['style'])
        mixed = marks | {'items': [item | {'id': 'route'}]}
        with self.assertRaises(ValueError):
            lab.run({'reviewed': pair}, previous=old, feedback=mixed)

    def test_feedback_is_bound_to_source_and_never_changes_targets(self):
        self.intent.CASES.append(sample('stable'))
        old = lab.run()
        item = dict(id='a', inputHash=old['cases'][0]['inputHash'], vote='issue', note='应改成 pair')
        marks = dict(schema=1, runId=old['runId'], candidate=old['candidate'], items=[item])
        new = lab.run(previous=old, feedback=marks)
        self.assertEqual(new['reviews'][0]['note'], item['note'])
        self.assertEqual(new['cases'][0]['expect'], {'action': 'chat'})
        self.assertEqual(new['dataset'], old['dataset'])
        self.assertEqual(new['rounds'][-1]['counts'], old['rounds'][-1]['counts'])
        self.assertEqual(lab.run(previous=new)['reviews'], new['reviews'])
        self.intent.CASES[0] = sample('a', question='同编号的另一件事')
        self.assertEqual(lab.run(previous=new, common_only=True)['reviews'], [])
        self.intent.CASES[0] = sample('a')
        with self.assertRaises(ValueError):
            lab.run(feedback=marks)
        for changed in (dict(runId=new['runId']), dict(candidate='other'), dict(items=[item, item]),
                        dict(items=[item | {'inputHash': 'other'}]), dict(items=[item | {'vote': 'change'}])):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                lab.run(previous=old, feedback=marks | changed)

    def test_new_inputs_have_no_invented_history(self):
        old = lab.run()
        extra = {'feedback': {'intent': [sample('b', expect={'action': 'pair'})]}}
        new = lab.run(extra, previous=old)
        latest = lab.run(extra, previous=new)
        self.assertEqual([r['counts']['intent']['total'] for r in latest['rounds']], [2, 1, 2, 2])
        first = old['rounds'][-1]['id']
        rows = {r['id']: r for r in latest['cases']}
        self.assertEqual(rows['a']['versions'][first], old['cases'][0]['after'])
        self.assertNotIn(first, rows['b'].get('versions', {}))

    def test_common_only_omits_changed_inputs_and_baselines_from_history_only(self):
        self.intent.CASES = [sample('a'), sample('b'), sample('c')]
        old = lab.run()
        self.intent.CASES = [sample('a'), sample('b', question='同编号的新问题'), sample('c')]
        self.intent.run = lambda case, version: result(
            'pair' if version == 0 and case['question'] == '样本-c' else 'chat')
        new = lab.run(previous=old, common_only=True)
        self.assertCountEqual(new['excludedHistory'], ['b', 'c'])
        self.assertEqual([r['counts']['intent'] for r in new['rounds']],
                         [dict(passed=2, total=3), dict(passed=1, total=1), dict(passed=3, total=3)])
        self.assertEqual([r['id'] for r in new['cases'] if r.get('versions')], ['a'])
        lab.check_record(new)

    def test_incompatible_history_is_rejected(self):
        old = lab.run()
        for field, value in (('question', '换了问题但保留旧指纹'), ('inputHash', 'changed'), ('split', 'holdout')):
            prior = copy.deepcopy(old)
            prior['cases'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.run(previous=prior)
        for field in ('baseline', 'candidate', 'dataset'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.run(previous=old | {field: 'changed'})
        # The previous record is valid in isolation, but the new experiment changed.
        self.intent.CASES = [sample('a', expect={'action': 'pair'})]
        with self.assertRaises(ValueError):
            lab.run(previous=old)
        self.intent.CASES = [sample('a')]
        self.intent.run = lambda case, version: result('chat' if version else 'pair')
        with self.assertRaises(ValueError):
            lab.run(previous=old)

    def test_history_cannot_award_a_failed_observation(self):
        self.intent.CASES = [sample('a', expect={'action': 'pair'})]
        prior = lab.run()
        with self.assertRaises(ValueError):
            lab.check_record(prior | {'summary': prior['summary'] | {'failed': []}})
        prior['rounds'][-1]['counts']['intent']['passed'] = 1
        with self.assertRaises(ValueError):
            lab.check_record(prior)
        prior['cases'][0]['after']['pass'] = True
        prior['summary'].update(fixed=['a'], failed=[])
        with self.assertRaises(ValueError):
            lab.run(previous=prior)

    def test_cli_snapshot_preserves_text_inside_a_single_data_assignment(self):
        text = '合成备注 </script><b>原文 & “引号”</b>'
        self.intent.CASES = [sample('a', question=text)]
        with tempfile.TemporaryDirectory() as root:
            with patch.object(sys, 'argv', ['learning_lab.py', '--out', root]), contextlib.redirect_stdout(io.StringIO()):
                lab.main()
            report = json.loads((Path(root) / 'report.json').read_text(encoding='utf-8'))
            html = (Path(root) / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(report['cases'][0]['question'], text)
        self.assertNotIn('</script><b>', html)
        self.assertNotIn('src="learning.js"', html)
        self.assertNotIn('href="learning.css"', html)
        data = html.split('window.LEARNING_REPORT=', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(data.rstrip(';')), report)


if __name__ == '__main__':
    unittest.main()
