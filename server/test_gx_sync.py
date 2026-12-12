"""App contract for the public GX v2.1 戊日子月 example, without a running engine."""
from datetime import datetime
import json
import unittest
from unittest.mock import patch

import advisory
from island_updates import favorable

VERSION = 'GX-120-TOPK-V2.1'
PILLARS = dict(year='己卯', month='丙子', day='戊午', hour='戊午')
FLOW = dict(luck='甲戌', year='丙午', month='己亥', day='庚戌', hour='甲申')
AT = '2026-12-02T16:28:00+08:00'
WINDOW = {'timezone': 'Asia/Shanghai', 'valid_until': '2026-12-02T17:00:00+08:00'}
PROFILE = {'hour_known': True, 'gender': 'female', 'pillars': PILLARS}
CHAPTER = {'book': '穷通宝鉴', 'chapter': '三冬戊土'}


class ObservationClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat('2026-12-02T16:30:00+08:00').astimezone(tz)


def sample():
    return {
        'schema': 'core-yongshen-input-0.1', 'input_origin': 'external_pillars',
        'pillars': PILLARS.copy(), 'samples': [{'at': AT, 'pillars': FLOW.copy()}],
    }


def response():
    # Keep the actual wire values and point-specific rankings in the published example.
    # Test-only tie and empty-set variants below exercise the other legal result shapes.
    source = dict(title='穷通宝鉴', section='三冬戊土', passage_id='U013Q-WU-WI-P05',
                  claim_role='method_basis', attached_to_confirmed_result=True,
                  proof_scope='static_cell_primary_secondary_only',
                  page_location='电子工作录文第 16 行')
    def reading(current):
        name, action_id, action_gain, direction_gain = (
            ('支寅', 22, '0.245294294120792', '0.132651833330842') if current
            else ('明甲', 0, '0.172870256403807', '0.281821419604706'))
        second_score = '0.125941887741470' if current else '0.143414233426452'
        second_element, second_gain = (('火', '0.100941887741470') if current
                                       else ('木', '0.147870256403807'))
        row = {
            'algorithm_version': VERSION, 'method':'GX-120-TOPK-V2::戊-子',
            'status':'determined', 'stage':2 if current else 0,
            'baseline':dict(day_stem='戊', natal_month='子', primary_god='丙', secondary_god='甲'),
            'actions':[dict(rank=1, id=action_id, name=name, delta_J=action_gain),
                       dict(rank=2, id=4, name='明丙', delta_J=second_score)],
            'directions':[dict(rank=1, elements=['木','火'], pure=True, V=direction_gain),
                          dict(rank=2, elements=[second_element], pure=True, V=second_gain)],
            'auxiliary':{'alternatives':[{'elements':['木','火']}]},
            'pillars':list(PILLARS.values()),
            'reason':'按本盘联合试算，首位五行方案为木、火。单动作首位为'+name+'。',
            'explanation':'按表 6.1。尊佐取法可查《穷通宝鉴》三冬戊土（U013Q-WU-WI-P05）。',
            'classical_citations':[source.copy()],
            'source_context':[dict(source, section='背景章', claim_role='chapter_context',
                                   attached_to_confirmed_result=False)],
            'evaluated':{'actions':32, 'directions':32}, 'k':2, 'action_scope':'all_32',
        }
        if current:
            row.update(at=AT, supplied_time_pillars=FLOW.copy())
            row['pillars'].extend(FLOW.values())
        return row
    return {
        'schema':'bazi-evidence-chain-0.2', 'engine_status':'computed', 'request_id':'example',
        'algorithm_version':VERSION, 'native_result':{'version':VERSION, 'pillars':PILLARS.copy()},
        'natal':reading(False), 'timeline':[reading(True)],
    }


def analyze(raw):
    with patch.object(advisory, 'remote', return_value=raw):
        return advisory.analyze(PROFILE, sample())


class GuiguiGXSyncTests(unittest.TestCase):
    def test_sample_preserves_both_rankings_and_precise_wire_scores(self):
        report = analyze(response())
        self.assertEqual(report['status'], 'ready')
        for side, name, action_gain, direction_gain in (
            ('natal','明甲','0.172870256403807','0.281821419604706'),
            ('current','支寅','0.245294294120792','0.132651833330842'),
        ):
            row = report[side]
            self.assertEqual(row['algorithm_version'], VERSION)
            self.assertEqual(row['baseline'], {'primary_god':'丙','secondary_god':'甲'})
            self.assertEqual(row['actions'][0], {'rank':1,'name':name,'delta_J':action_gain})
            self.assertEqual(row['directions'][0],
                             {'rank':1,'elements':['木','火'],'pure':True,'V':direction_gain})
            self.assertEqual(row['alternatives'], [{'elements':['木','火'],'primary':[],'secondary':[]}])
        self.assertEqual(favorable(report), '木、火')

    def test_only_bound_classic_and_chapter_are_public(self):
        raw = response()
        current = raw['timeline'][0]
        current['classical_citations'].extend([
            dict(current['classical_citations'][0], section=''),
            current['source_context'][0],
            dict(current['classical_citations'][0], title='未附着', attached_to_confirmed_result=False),
        ])
        raw['natal']['classical_citations'] = []
        report = analyze(raw)
        self.assertEqual(report['natal']['citations'], [])
        self.assertEqual(report['current']['citations'], [CHAPTER])
        self.assertEqual(report['citations'], [CHAPTER])
        visible = json.dumps(report, ensure_ascii=False)
        for internal in ('U013Q-', '表 6.1', '电子工作录文', '背景章', '未附着'):
            self.assertNotIn(internal, visible)

    def test_tied_directions_stay_separate_and_action_ties_survive(self):
        raw = response()
        current = raw['timeline'][0]
        current['auxiliary']['alternatives'].append({'elements':['水']})
        for key, alternate in [('actions', {'id':5,'name':'藏丙'}), ('directions', {'elements':['水']})]:
            records = current[key]
            records[1]['rank'] = 3
            records.insert(1, dict(records[0], **alternate))
        report = analyze(raw)
        self.assertEqual([r['rank'] for r in report['current']['actions']], [1,1,3])
        self.assertEqual([r['rank'] for r in report['current']['directions']], [1,1,3])
        self.assertEqual(favorable(report), '木、火 或 水')

    def test_winning_empty_direction_is_no_additional_need(self):
        raw = response()
        current = raw['timeline'][0]
        current.update(status='no_additional_need', auxiliary={'alternatives': []},
                       reason='本盘没有通过逐项增益和真子集比较的非空五行方案。')
        current['directions'] = [
            dict(rank=1, elements=[], pure=True, V='0'),
            dict(rank=2, elements=['木'], pure=False, V='-0.1'),
        ]
        report = analyze(raw)
        self.assertEqual(report['current']['alternatives'], [])
        self.assertEqual(report['current']['directions'][0]['elements'], [])
        self.assertEqual(report['current']['actions'][0]['name'], '支寅')
        self.assertEqual(favorable(report), '无需额外辅助')

    def test_legacy_without_rankings_preserves_priorities(self):
        raw = response()
        del raw['algorithm_version']
        raw['native_result']['version'] = 'core-yongshen-0.4.0'
        for row in (raw['natal'],raw['timeline'][0]):
            for key in ('algorithm_version','actions','directions','baseline'):
                del row[key]
            row['auxiliary']['alternatives'][0].update(primary='火',secondary=['木'])
        report = analyze(raw)
        self.assertFalse(report['current'].get('actions'))
        self.assertEqual(favorable(report), '辅木、主火')

    def test_requested_rankings_compare_actual_points_in_chat(self):
        question = '我的本命和此刻单动作分别排第一是什么？'
        raw = response()
        actions = raw['timeline'][0]['actions']
        actions[1]['rank'] = 3
        actions.insert(1, dict(actions[0], id=1, name='藏甲'))

        def model(system, payload, limit):
            if system == advisory.ROUTING:
                return {'route':'personal','reading_scope':'compare'}
            self.assertEqual(payload['evidence'], {})
            points = payload['native']
            for side, winners in [('natal',['明甲']), ('current',['支寅','藏甲'])]:
                point = points[side]
                self.assertFalse(point.get('source_ids'))
                self.assertNotIn('directions', point)
                self.assertNotIn('baseline', point)
                self.assertEqual([row['name'] for row in point['actions']], winners)
                self.assertTrue(all(row['rank'] == 1 for row in point['actions']))
            # A stale or fabricated source ID returned by the model must not create a citation.
            return {'answer':'本命明甲，此刻支寅和藏甲并列。','source_ids':['natal_0','current_0']}
        with (patch.object(advisory, 'remote', return_value=raw),
              patch.object(advisory, 'datetime', ObservationClock),
              patch.object(advisory, 'model_json', side_effect=model)):
            answer, citations = advisory.answer(question, {}, PROFILE, sample(), observation_context=WINDOW)
        for action in ('明甲','支寅','藏甲'):
            self.assertIn(action,answer)
        self.assertEqual(citations, [])

    def test_explicit_method_basis_question_keeps_only_the_verified_chapter(self):
        question = '我本命的尊佐取法出自哪部经典、哪一章？'
        def model(system, payload, limit):
            if system == advisory.ROUTING:
                return {'route':'personal','reading_scope':'natal'}
            self.assertEqual(set(payload['native']), {'natal'})
            natal = payload['native']['natal']
            self.assertEqual(natal['baseline'],{'primary_god':'丙','secondary_god':'甲'})
            self.assertEqual(list(payload['evidence'].values()), [CHAPTER])
            return {'answer':'戊日子月的取法以丙为尊、甲为佐。','source_ids':natal['source_ids']}
        with (patch.object(advisory, 'remote', return_value=response()),
              patch.object(advisory, 'datetime', ObservationClock),
              patch.object(advisory, 'model_json', side_effect=model)):
            answer, citations = advisory.answer(question, {}, PROFILE, sample(), observation_context=WINDOW)
        self.assertIn('丙', answer)
        self.assertEqual(citations, [CHAPTER])

    def test_pre_luck_sample_preserves_null_luck_and_audited_timestamp(self):
        payload = sample()
        payload['samples'][0]['pillars']['luck'] = None
        raw = response()
        current = raw['timeline'][0]
        current.update(stage=1)
        current['pillars'][4] = None
        current['supplied_time_pillars']['luck'] = None
        with patch.object(advisory, 'remote', return_value=raw) as upstream:
            report = advisory.analyze(PROFILE, payload)
        asked = upstream.call_args.args[2]
        self.assertEqual(asked['schema'], 'gx-universal-input-2.1')
        self.assertIsNone(asked['samples'][0]['pillars']['luck'])
        self.assertEqual(asked['pillars'], PILLARS)
        self.assertEqual(report['current']['at'], AT)

    def test_unknown_gender_does_not_turn_missing_luck_into_pre_luck(self):
        payload = sample()
        payload['samples'][0]['pillars']['luck'] = None
        with patch.object(advisory, 'remote') as upstream:
            with self.assertRaises(advisory.Fault) as exc:
                advisory.analyze(dict(PROFILE, gender=''), payload)
        self.assertEqual(exc.exception.code, 'invalid_chart')
        upstream.assert_not_called()

    def test_explanation_uses_only_the_requested_points_computed_facts(self):
        def model(system, data, limit):
            if system == advisory.ROUTING:
                return {'route':'personal','reading_scope':'none'}
            self.assertEqual(set(data['native']), {'current'})
            current = data['native']['current']
            self.assertEqual(current['directions'][0]['elements'], ['木','火'])
            self.assertEqual(current['actions'][0]['name'], '支寅')
            self.assertNotIn('U013Q-',str(data))
            self.assertEqual(current['baseline'], {'primary_god':'丙','secondary_god':'甲'})
            return {'answer':'这个月的取法以丙为尊、甲为佐。此刻试算首位是木、火共同入选，单动作首位是支寅。',
                    'source_ids':current['source_ids']}
        with (patch.object(advisory, 'remote', return_value=response()),
              patch.object(advisory, 'datetime', ObservationClock),
              patch.object(advisory, 'model_json', side_effect=model)):
            answer, citations = advisory.answer('我今天的喜用为什么是木火？', {}, PROFILE, sample(),
                                               observation_context=WINDOW)
        self.assertIn('支寅', answer)
        self.assertEqual(citations, [CHAPTER])

    def test_general_question_about_the_two_rankings_needs_no_personal_chart(self):
        def model(system, data, limit):
            if system == advisory.ROUTING:
                return {'route':'theory','reading_scope':'none','ids':[]}
            self.assertIn('gx_method',data['native'])
            self.assertEqual(data['evidence'], {})
            return {'answer':'单动作逐项试算，五行方向按组合一起试算。','source_ids':[]}
        with (patch.object(advisory, 'analyze') as analyze_user,
              patch.object(advisory, 'model_json', side_effect=model)):
            text, citations = advisory.answer('两个榜分别是什么意思？', {}, None, None)
        analyze_user.assert_not_called()
        self.assertIn('单动作', text)
        self.assertIn('五行方向', text)
        self.assertEqual(citations, [])

    def test_malformed_gx_rankings_fail_closed(self):
        for mutate in (
            lambda row:row['actions'][0].update(delta_J='NaN'),
            lambda row:row['actions'][0].update(name='错误动作'),
            lambda row:row['directions'][0].update(elements=['天']),
            lambda row:row['directions'][0].update(pure='true'),
            lambda row:row['auxiliary']['alternatives'][0].update(elements=['水']),
        ):
            with self.subTest(mutate=mutate):
                raw = response()
                mutate(raw['timeline'][0])
                with self.assertRaises(advisory.Fault) as exc:
                    analyze(raw)
                self.assertEqual(exc.exception.code,'invalid_analysis')


if __name__ == '__main__':
    unittest.main()
