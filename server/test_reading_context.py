from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import reading_context as rc


LOCAL = ZoneInfo('Asia/Shanghai')
AT = datetime(2026, 12, 4, 12, tzinfo=LOCAL)
PROFILE = {'pillars':{'year':'己卯','month':'丙子','day':'戊午','hour':'戊午'}, 'hour_known':True}
FLOW = {'year':'丙午','month':'己亥','day':'壬子','hour':'丙午','luck':'甲戌'}


class ReadingContextTests(unittest.TestCase):
    def test_reference_natal_facts_have_position_and_principal_qi(self):
        d = rc.build(PROFILE, ['chart'], now=AT)
        self.assertEqual(d['periods'], {})
        natal = d['natal']
        self.assertEqual(natal['day_master']['element'],'土')
        self.assertEqual(natal['pillars']['year']['stem']['ten_god'],'劫财')
        self.assertEqual(natal['month_command']['season'],'仲冬')
        self.assertEqual(natal['month_command']['main_qi']['ten_god'],'正财')
        self.assertEqual([h['ten_god'] for h in natal['pillars']['day']['hidden_stems']], ['正印','劫财'])
        self.assertEqual(natal['day_master_element_roots'],
                         [{'position':'日柱','stem':'己'},{'position':'时柱','stem':'己'}])
        self.assertIn(dict(positions=['月柱','日柱'],relation='六冲',characters='子午'),natal['interactions'])

    def test_every_day_master_has_the_ten_gods_in_visible_and_hidden_stems(self):
        labels = {'比肩','劫财','食神','伤官','偏财','正财','七杀','正官','偏印','正印'}
        for master in rc._STEMS:
            self.assertEqual({rc._stem(s, master)['ten_god'] for s in rc._STEMS}, labels)
            for branch in rc._BRANCHES:
                self.assertIn(rc._HIDDEN[branch][0], rc._STEMS)
        self.assertEqual(rc._stem('己','甲')['ten_god'],'正财')
        self.assertEqual(rc._stem('己','乙')['ten_god'],'偏财')
        self.assertEqual(rc._stem('庚','乙')['ten_god'],'正官')

    def test_threepillar_chart_can_answer_civil_year_or_month_without_luck(self):
        profile = dict(PROFILE,hour_known=False)
        d = rc.build(profile, ['luck','year','month'], flow=FLOW, observed_at=AT.isoformat(), now=AT)
        self.assertEqual(set(d['natal']['pillars']), {'year','month','day'})
        self.assertIn('时柱未知', d['limits'][0])
        self.assertEqual(d['periods']['luck']['status'], 'unavailable')
        self.assertEqual(d['periods']['year']['pillar']['ganzhi'], '丙午')
        self.assertEqual(d['periods']['month']['pillar']['ganzhi'], '己亥')
        self.assertEqual(d['periods']['month']['background_at_observation'], {'流年':'丙午'})
        self.assertNotIn('hour', d['periods'])
        self.assertNotIn('day', d['periods'])

    def test_solar_boundaries_at_the_second_match_the_app(self):
        lichun = datetime(2026,2,4,4,2,8,tzinfo=LOCAL)
        for when,expected in ((lichun - timedelta(seconds=1), ('乙巳','己丑')),
                              (lichun, ('丙午','庚寅'))):
            p = rc.calendar_periods(when.astimezone(timezone.utc))
            self.assertEqual((p['year'][0], p['month'][0]), expected)
        at = datetime(2026,12,7,10,52,32,tzinfo=LOCAL)
        self.assertEqual(rc.calendar_periods(at-timedelta(microseconds=1))['month'][0], '己亥')
        self.assertEqual(rc.calendar_periods(at)['month'][0], '庚子')

    def test_natural_year_or_month_separate_the_periods_and_preserve_local_zone(self):
        ny = AT.astimezone(ZoneInfo('America/New_York'))
        d = rc.build(PROFILE, ['year','month'], now=ny)['periods']
        ys=d['year']['civil_window']['segments']
        self.assertEqual([s['pillar']['ganzhi'] for s in ys], ['乙巳','丙午'])
        self.assertEqual(ys[0]['until_exclusive'], '2026-02-03T15:02:08-05:00')
        ms=d['month']['civil_window']['segments']
        self.assertEqual([s['pillar']['ganzhi'] for s in ms], ['己亥','庚子'])
        self.assertEqual(ms[0]['until_exclusive'],ms[1]['starts_at'])
        self.assertEqual(ms[0]['starts_at'],'2026-12-01T00:00:00-05:00')
        self.assertEqual(ms[1]['until_exclusive'],'2027-01-01T00:00:00-05:00')
        self.assertIn(dict(positions=['月柱','流年'],relation='六冲',characters='子午'),
                      d['year']['interactions'])

    def test_observation_cannot_guess_stale_luck_but_terms_can_still_be_read(self):
        for when,month in ((AT-timedelta(days=1),'己亥'),(AT+timedelta(seconds=1),'己亥'),(AT,'庚子')):
            d = rc.build(PROFILE, ['luck','year'], flow=dict(FLOW,month=month), observed_at=when.isoformat(), now=AT)
            self.assertEqual(d['periods']['luck'], {'status':'unavailable'})
            self.assertEqual(d['periods']['year']['pillar']['ganzhi'], '丙午')
            self.assertNotIn('background_at_observation', d['periods']['year'])

    def test_day_and_hour_use_the_same_five_layer_observation(self):
        sampled = AT - timedelta(seconds=13)
        observed_at = sampled.astimezone(timezone.utc).isoformat()
        chart = rc.build(PROFILE, ['day','hour'], flow=FLOW, observed_at=observed_at, now=AT)
        self.assertEqual(chart['observation'], {
            'at':observed_at, 'local_at':sampled.isoformat(), 'pillars':FLOW, 'luck_status':'ready',
        })
        self.assertEqual(set(chart['periods']), {'day','hour'})
        for kind, expected in [('day','壬子'), ('hour','丙午')]:
            period = chart['periods'][kind]
            self.assertEqual(period['pillar']['ganzhi'], expected)
            self.assertEqual(period['observed_at'], observed_at)
            self.assertTrue(period['interactions'])
        self.assertIn({'positions':['日柱','流日'],'relation':'六冲','characters':'午子'},
                      chart['periods']['day']['interactions'])
        self.assertIn({'positions':['流日','流时'],'relation':'六冲','characters':'子午'},
                      chart['periods']['hour']['interactions'])
        self.assertEqual(chart['natal']['pillars']['day']['ganzhi'], PROFILE['pillars']['day'])

    def test_chart_can_explain_which_flow_layers_exist_before_first_luck(self):
        flow = dict(FLOW, luck=None)
        chart = rc.build(PROFILE, ['chart'], flow=flow, observed_at=AT.isoformat(), now=AT)
        self.assertEqual(chart['periods'], {})
        self.assertEqual(chart['observation']['pillars'], flow)
        self.assertEqual(chart['observation']['luck_status'], 'before_first_luck')

    def test_day_and_hour_never_take_a_missing_stale_or_wrong_clock_sample(self):
        cases = (
            (PROFILE, None, None, AT),
            (dict(PROFILE, hour_known=False), FLOW, AT, AT),
            (PROFILE, {k:v for k,v in FLOW.items() if k!='luck'}, AT, AT),
            (PROFILE, dict(FLOW, day='甲子'), AT, AT),
            (PROFILE, dict(FLOW, hour='甲子'), AT, AT),
            (PROFILE, FLOW, AT, AT.astimezone(ZoneInfo('America/New_York'))),
            (PROFILE, FLOW, AT, AT + timedelta(days=1)),
            (PROFILE, FLOW, AT + timedelta(seconds=1), AT),
            (PROFILE, FLOW, AT, AT.replace(hour=13)),
        )
        for profile, flow, sampled, now in cases:
            with self.subTest(flow=flow, sampled=sampled, now=now):
                chart = rc.build(profile, ['day','hour'], flow=flow,
                                 observed_at=sampled.isoformat() if sampled else None, now=now)
                self.assertNotIn('observation', chart)
                self.assertEqual(chart['periods'], {'day':{'status':'unavailable'}, 'hour':{'status':'unavailable'}})

    def test_new_day_opens_at_23_in_the_observation_timezone(self):
        late = AT.replace(hour=22, minute=59)
        before = dict(FLOW, day='壬子', hour='辛亥')
        after = dict(FLOW, day='癸丑', hour='壬子')
        midnight_branch = late + timedelta(minutes=1)
        for flow, sampled in [(before, late), (after, midnight_branch)]:
            chart = rc.build(PROFILE, ['day','hour'], flow=flow, observed_at=sampled.isoformat(), now=sampled)
            self.assertEqual(chart['observation']['pillars'], flow)
        stale = rc.build(PROFILE, ['day','hour'], flow=before, observed_at=late.isoformat(), now=midnight_branch)
        self.assertNotIn('observation', stale)

    def test_luck_requires_sync_with_ephemeris_and_timeline(self):
        schedule = {'current':{'pillar':'甲戌','starts_at':'2020-01-01','ends_before':'2030-01-01'}}
        with patch('luck_periods.timeline',return_value=schedule) as get:
            d = rc.build(PROFILE, ['luck','month'],flow=FLOW,observed_at=AT.isoformat(), now=AT)
        get.assert_called_once_with(PROFILE,AT,expected_luck='甲戌')
        self.assertEqual(d['periods']['luck']['timeline'], schedule)
        self.assertEqual(d['periods']['month']['background_at_observation'],{'大运':'甲戌','流年':'丙午'})
        with patch('luck_periods.timeline',return_value=None):
            d = rc.build(PROFILE, ['luck'], flow=dict(FLOW,luck=None),observed_at=AT.isoformat(),now=AT)
        self.assertEqual(d['periods']['luck']['status'], 'before_first_luck')
        self.assertNotIn('pillar',d['periods']['luck'])

    def test_no_chart_or_impossible_ganzhi(self):
        self.assertEqual(rc.build(None,['chart'])['status'],'unavailable')
        self.assertEqual(rc.build(dict(PROFILE,pillars=dict(PROFILE['pillars'],month='甲丑')),['chart'])['natal'],{})
