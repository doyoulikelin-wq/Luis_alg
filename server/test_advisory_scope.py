"""Offline tests for personal reading selection. All birth and result rows are synthetic."""
import copy
import hashlib
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import advisory

NOW = datetime(2026,12,2,6,30,tzinfo=timezone.utc)
AT = '2026-12-02T06:25:00Z'
PILLARS = dict(year='甲子',month='丙寅',day='戊辰',hour='壬子')
FLOW = dict(year='丙午',month='己亥',day='壬子',hour='丁未',luck='甲寅')
PROFILE = dict(hour_known=True,pillars=PILLARS,birth_timezone='Europe/London')
CONTEXT = dict(timezone='Asia/Shanghai',valid_until='2026-12-02T07:00:00Z')


def native(at=AT):
    return dict(schema='core-yongshen-input-0.1',input_origin='external_pillars',pillars=PILLARS,
                samples=[{'at':at,'pillars':FLOW}])


def row(elements, chapter):
    return {'status':'determined','auxiliary':{'alternatives':[{'elements':elements,'primary':elements[0],
             'secondary':elements[1:] or None}]},'classical_citations':[
             {'title':'子平真诠','section':chapter,'claim_role':'method_basis','attached_to_confirmed_result':True},
             {'title':'诊断资料','section':'候选','claim_role':'diagnostic','attached_to_confirmed_result':False}]}


def response(at=AT):
    current = row(['金','水'],'流盘')
    current['auxiliary']['alternatives'].append({'elements':['土'],'primary':None,'secondary':None})
    current.update(at=at,supplied_time_pillars=FLOW)
    return {'schema':'bazi-evidence-chain-0.2','engine_status':'computed','request_id':'fixture',
            'native_result':{'pillars':PILLARS},'natal':row(['火'],'本命'),'timeline':[current]}


class FixedClock(datetime):
    @classmethod
    def now(cls,tz=None):
        return NOW.astimezone(tz or timezone.utc)


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.clock = patch.object(advisory,'datetime',FixedClock)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def answer(self,question,*,at=AT,raw=None,memory=None,profile=PROFILE,context=CONTEXT,scope='none',model_route='personal',supplied=True):
        def model(prompt,payload,_limit):
            if prompt == advisory.ROUTING:
                return {'route':model_route,'reading_scope':scope}
            if payload.get('chart_limit') in ('missing_profile','saved_no_chart'):
                store = payload['profile_saved']
                return {'answer':'你的生辰已经保存了，缺少排盘结果。' if store else '我还没有能核对的命盘，个人喜用暂时定不下来。','source_ids':[]}
            return {'answer':'普通对话','source_ids':[]}
        with patch.object(advisory,'remote',return_value=raw or response(at)), patch.object(advisory,'model_json',side_effect=model):
            return advisory.answer(question,memory or {},profile,native(at) if supplied else None,observation_context=context)

    def test_natal_and_current_never_borrow_one_anothers_elements_or_sources(self):
        natal,citations = self.answer('我的本命喜用是什么？')
        self.assertIn('火',natal); self.assertNotIn('金',natal)
        self.assertEqual([c['chapter'] for c in citations],['本命'])
        current,citations = self.answer('我今天的喜用是什么？')
        self.assertIn('14:25',current); self.assertIn('北京时间',current)
        self.assertIn('金、水共同需要（主用金，辅助水）',current); self.assertIn('或土',current)
        self.assertNotIn('火',current); self.assertIn('全天',current)
        self.assertEqual([c['chapter'] for c in citations],['流盘'])

    def test_both_rows_only_for_comparison(self):
        message,cites=self.answer('我的本命和此刻喜用一样吗？')
        self.assertIn('火',message);self.assertIn('金',message)
        self.assertEqual([c['chapter'] for c in cites],['本命','流盘'])

    def test_no_current_when_no_luck_echo(self):
        n=native();n['samples']=[]
        raw=response();raw['timeline']=[]
        with patch.object(advisory,'remote',return_value=raw):
            msg,cite=advisory.answer('我今天的喜用是什么',{},PROFILE,n,observation_context=CONTEXT)
        self.assertIn('本命结果',msg);self.assertIn('缺少',msg);self.assertNotIn('火',msg);self.assertEqual(cite,[])

    def test_no_additional_need_scope_and_diagnostic_statuses(self):
        for status in ('no_additional_need','outside_supported_domain','out_of_scope',
                       'undetermined','undetermined_pending','not_determined','indeterminate'):
            with self.subTest(status=status):
                raw=response()
                raw['timeline'][0].update(status=status,auxiliary=None,explanation='五层中出现超出已验证的组合。')
                text,cites=self.answer('此刻喜用是什么？',raw=raw)
                self.assertNotIn('主用火',text)
                if status=='no_additional_need':self.assertIn('无需额外',text)
                else:self.assertIn('无法确定',text);self.assertEqual(cites,[])

    def test_full_day_other_date_and_other_hour(self):
        text,_=self.answer('今天一整天我的喜用是什么')
        self.assertIn('全天各时段尚未逐一核算',text)
        for question in ('我明天的喜用是什么','我的12月3日喜用是什么','今天晚上9点我的喜用是什么'):
            text,cites=self.answer(question);self.assertIn('指定',text);self.assertNotIn('金',text);self.assertEqual(cites,[])
        text,_=self.answer('我的2026年12月2日喜用是什么');self.assertIn('金',text)

    def test_expiry_wrong_hour_and_timezone(self):
        for context in ({**CONTEXT,'valid_until':'2026-12-02T06:30:00Z'},
                        {**CONTEXT,'timezone':'America/New_York'},{**CONTEXT,'timezone':'nowhere'},
                        {'timezone':'Asia/Shanghai','valid_until':'invalid'}):
            with self.subTest(context=context):
                text,cites=self.answer('此刻喜用是什么',context=context)
                self.assertNotIn('主用金',text);self.assertEqual(cites,[])
        text,_=self.answer('今天喜用是什么',at='2026-12-02T08:00:00Z')
        self.assertIn('晚于现在',text)

    def test_legacy_client_returns_its_timepoint_not_the_birth_zone(self):
        text,cites=self.answer('今天喜用是什么',context=None)
        self.assertIn('14:25（北京时间）',text);self.assertIn('全天各时段尚未逐一核算',text)
        self.assertNotIn('London',text);self.assertTrue(cites)
        text,cites=self.answer('现在喜用是什么',context=None,at='2026-12-01T06:25:00Z')
        self.assertNotIn('主用金',text);self.assertEqual(cites,[])

    def test_acknowledgement_is_local_and_adjacent(self):
        current=[{'role':'user','content':'我今天的喜用是什么？','is_current':True},
                 {'role':'assistant','content':'请先填写生辰资料。','is_current':True}]
        for context in ({'archive':current},{'current_thread':current}):
            text,cites=self.answer('填了',memory=context);self.assertIn('金',text);self.assertEqual(cites[0]['chapter'],'流盘')
        text,_=self.answer('填了',memory={'archive':[dict(r,is_current=False) for r in current]})
        self.assertIn('保存',text);self.assertNotIn('哪一项',text)
        interrupted=current+[{'role':'user','content':'我们聊聊旅行','is_current':True},
                             {'role':'assistant','content':'你打算去哪？','is_current':True}]
        text,cites=self.answer('我填好了',memory={'archive':interrupted})
        self.assertEqual(text,'普通对话');self.assertEqual(cites,[])

    def test_profile_exists_and_there_is_no_chart(self):
        text,_=self.answer('今天喜用是什么',supplied=False)
        self.assertIn('已经保存',text);self.assertNotIn('先填写',text)
        text,_=self.answer('今天喜用是什么',supplied=False,profile=None)
        self.assertIn('暂时定不下来',text);self.assertNotIn('填写',text)

    def test_response_contract_is_bound_to_chart_time_and_status(self):
        for change in (
            lambda r:r.update(request_id=''),lambda r:r.update(engine_status='sample'),
            lambda r:r['native_result'].update(pillars={**PILLARS,'day':'乙卯'}),
            lambda r:r['timeline'].append(copy.deepcopy(r['timeline'][0])),
            lambda r:r['timeline'][0].update(at='2026-12-02T06:24:00Z'),
            lambda r:r['timeline'][0].update(supplied_time_pillars={**FLOW,'luck':'甲子'}),
            lambda r:r['timeline'][0].update(status='mystery'),
            lambda r:r['timeline'][0].update(status='undetermined'),
            lambda r:r['timeline'][0]['auxiliary']['alternatives'][0].update(primary='火'),
            lambda r:r['timeline'][0].update(auxiliary=None)):
            raw=response();change(raw)
            with self.subTest(change=repr(change)),patch.object(advisory,'remote',return_value=raw):
                with self.assertRaises(advisory.Fault) as failure: advisory.analyze(PROFILE,native())
                self.assertEqual(failure.exception.code,'invalid_analysis')

    def test_direct_gx_result_authors_the_answer_from_the_verified_point(self):
        import streaming
        from test_gx_sync import response as gx_response, sample, WINDOW, ObservationClock, PROFILE as gx_profile
        raw = gx_response()
        quote = '甲例有前提。'
        row = raw['timeline'][0]['classical_citations'][0]
        row.update(quote=quote, quote_sha256=hashlib.sha256(quote.encode()).hexdigest(),
                   source_kind='classical_primary_body', verification_status='archived_source_and_excerpt_hash_verified')
        sent = []
        def generate(prompt,data,purpose,emit):
            self.assertEqual(purpose,'answer')
            self.assertEqual(set(data['native']),{'current'})
            self.assertIn('木、火共同需要',data['verified_result'])
            self.assertEqual(data['evidence']['current_0']['quote'],quote)
            self.assertIn('试算',prompt)
            self.assertFalse(sent,'a result template should not precede the generated answer')
            for part in ('["current_0"]\n当前木、火共同需要。全天各时段尚未逐一核算。取法见','〖引1〗','。两项须合看。'):
                emit(part)
        with (patch.object(advisory,'datetime',ObservationClock),
              patch.object(advisory,'remote',return_value=raw),
              patch.object(advisory,'model_json',side_effect=AssertionError('unambiguous result needs no classifier')),
              patch.object(streaming,'model_text',side_effect=generate)):
            text,citations = advisory.answer('我今天的喜用是什么？',{},gx_profile,sample(),
                                               observation_context=WINDOW,on_delta=sent.append)
        self.assertEqual(text,''.join(sent))
        self.assertIn('全天各时段尚未逐一核算',text)
        self.assertIn('“甲例有前提”',text)
        self.assertEqual(citations,[{'book':'穷通宝鉴','chapter':'三冬戊土'}])

    def test_joint_result_meaning_cannot_fall_through_to_other_day_masters(self):
        question = '我看不懂你说的喜用木火共同需要，到底什么意思？'
        history = {'current_thread':[{'role':'assistant','content':'按你的本命，木火共同需要。'}]}
        def model(prompt,data,purpose):
            if purpose=='routing':
                return dict(route='theory',reading_focus=[],knowledge_terms=['冬月调候','印星'])
            self.assertEqual(set(data['native']),{'joint_reading'})
            self.assertFalse(data['evidence'])
            meaning = data['native']['joint_reading']
            for fact in ('单独加入都有正增益', '联合净增益比只取其中任何一部分都高',
                         '结果中明确标出的主用和辅助', '用量比例不能从排名推出'):
                self.assertIn(fact, meaning)
            return {'answer':'就是把两项当作一组来比较。','source_ids':[]}
        with (patch.object(advisory,'model_json',side_effect=model),
              patch.object(advisory.classics_search,'retrieve') as retrieve,
              patch.object(advisory,'analyze') as analyze):
            text,citations = advisory.answer(question,history,PROFILE,native())
        retrieve.assert_not_called()
        analyze.assert_not_called()
        self.assertIn('一组',text)
        self.assertEqual(citations,[])

    def test_joint_result_why_binds_to_own_chart_despite_theory_classification(self):
        from test_gx_sync import response as gx_response, sample, PROFILE as gx_profile
        def model(prompt,data,purpose):
            if purpose=='routing':
                return dict(route='theory',reading_focus=[],knowledge_terms=['乙木','冬月调候'],result_followup='basis')
            self.assertEqual(data['reading_focus'],['favorable'])
            self.assertTrue(data['native']['natal']['alternatives'])
            self.assertEqual({r['chapter'] for r in data['evidence'].values()},{'三冬戊土'})
            return {'answer':'本命组合的两项是一起比较出来的。','source_ids':[]}
        with (patch.object(advisory,'model_json',side_effect=model),
              patch.object(advisory.classics_search,'retrieve') as retrieve,
              patch.object(advisory,'remote',return_value=gx_response())):
            text,citations = advisory.answer('为什么我的本命选了木火共同需要？',{},gx_profile,sample())
        retrieve.assert_not_called()
        self.assertTrue(text)
        self.assertEqual(citations,[])

    def test_mixed_personal_and_named_book_request_keeps_general_evidence_separate(self):
        from test_gx_sync import response as gx_response, sample, PROFILE as gx_profile
        question = '请解释我的本命喜用，也讲讲《子平真诠》怎样看月令，给个出处。'
        general = {'theory_1':{'book':'子平真诠','chapter':'示例篇','scope':'通则','quote':'甲例已核。'}}
        def generate(prompt,data,purpose):
            if purpose=='routing':
                return {'route':'personal','reading_scope':'natal','knowledge_terms':['月令']}
            self.assertEqual(set(data['native']),{'natal'})
            self.assertNotIn('delta_J',data['native']['natal']['actions'][0])
            self.assertNotIn('V',data['native']['natal']['directions'][0])
            self.assertNotIn('theory_1',data['native']['natal']['source_ids'])
            self.assertEqual(data['evidence']['theory_1']['quote'],'甲例已核。')
            self.assertIn('不支持个人结论',data['evidence']['theory_1']['use'])
            return {'answer':'原句为〖引1〗。','source_ids':['theory_1']}
        with (patch.object(advisory,'model_json',side_effect=generate),
              patch.object(advisory.classics_search,'retrieve',return_value=general) as retrieve,
              patch.object(advisory,'remote',return_value=gx_response())):
            text,citations = advisory.answer(question,{},gx_profile,sample())
        retrieve.assert_called_once_with(question,terms=['月令'],limit=3,birth_pillars=gx_profile['pillars'])
        self.assertIn('甲例已核',text)
        self.assertEqual(citations,[{'book':'子平真诠','chapter':'示例篇'}])

    def test_stale_gx_result_never_acquires_a_new_explanation_or_citation(self):
        from test_gx_sync import response as gx_response, sample, PROFILE as gx_profile
        import streaming
        expired = {'timezone':'Asia/Shanghai','valid_until':'2026-12-02T02:00:00Z'}
        with (patch.object(advisory,'remote',return_value=gx_response()),
              patch.object(streaming,'model_text',side_effect=AssertionError('invalid time window'))):
            text,citations = advisory.answer('今天喜用是什么',{},gx_profile,sample(),observation_context=expired,
                                               on_delta=lambda _part:None)
        self.assertEqual(citations,[])
        self.assertNotIn('共同需要',text)

    def test_other_personal_and_theoretical_questions_keep_model_semantics(self):
        for question,route in [('我今天为什么会有这样的喜用？','personal'),('什么是我的喜用神？','chat'),
                               ('我的喜用对婚姻有何影响？','personal'),('我的工作怎么选？','personal')]:
            text,_=self.answer(question,model_route=route);self.assertEqual(text,'普通对话')


if __name__=='__main__':
    unittest.main()
