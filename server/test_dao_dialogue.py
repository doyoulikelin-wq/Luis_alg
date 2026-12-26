"""Capture the actual model input without network, real accounts or private passages."""
import json
import os
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo

import dao_dialogue as dao
from storage import Fault

ZONE=ZoneInfo('Asia/Shanghai')
NOW=datetime(2026,12,11,20,46,tzinfo=ZONE)
P={'name':'private alias', 'gender':'male', 'pillars':'丙戌 庚子 己亥 癸酉'.split(),
   'profile':{'birthplace':'hidden place'}}
Q='我认为不能凭半合就说已经化水。你按哪条原文？'
S={'ref1':dict(book='示例篇',chapter='示例章',quote='甲乙同看。')}
ROOT=Path(os.environ.get('GUIGUI_RELATIONS_ROOT','/opt/example-app/relations'))


class Dialogue(TestCase):
    def test_explicit_no_chart_turn_omits_prior_chart_and_notes(self):
        old = dict(user='先看我的盘', assistant='已有月令', insights={'kind':'经验'})
        result = self.reply('同阴阳为食神。',question='先不看我的八字，按甲木举例。',history=[old])
        self.assertEqual(set(self.writer),{'route','question'})
        self.assertEqual(result['citations'],[])
        self.assertIn('charts',result['evidence'])
        self.reply('有空时请把照片发一下。',question='把“快发照片”改得客气些。',history=[old])
        self.assertNotIn('evidence',self.writer)

    def test_audit_uses_actual_exchange_and_cannot_replace_opening(self):
        old = dict(user='这一档是多少',assistant='这里有已核实的分值。',insights={'point':'仅用户的推测'})
        for edited,expected in [('保留。','先验。'), ('已给分值。','已给分值。'),
                                ('〖引999〗。','先验。'), (Fault(502,'edit','failed'),'先验。')]:
            inputs=[]
            def emit(system,data,purpose,callback):
                inputs.append(data)
                if len(inputs)==2 and isinstance(edited,Exception):
                    raise edited
                callback('先验。' if len(inputs)==1 else edited)
            with patch.object(dao,'model_text',side_effect=emit), \
                 patch.object(dao,'_sources',return_value=({},{})), \
                 patch.object(dao.advisory,'model_json',return_value={}):
                result=dao.answer([P],'basic','general','这个减量的敏感度呢？',[old],NOW,ZONE)
            self.assertEqual(inputs[1]['recent'],[{'user':old['user'],'answer':old['assistant']}])
            self.assertEqual(result['assistant'],inputs[0]['opening']+'\n\n'+expected)

    def test_no_chart_followup_keeps_only_independent_turns(self):
        old = dict(user='先看我的盘',assistant='旧盘细节',insights={})
        for q in ('脱离命盘，解释食神。','只谈理论，不看盘。','先不看我的八字，翻译“2026年2月30日”。'):
            self.reply('只说原理。',question=q,history=[old])
            self.assertEqual(set(self.writer),{'route','question'})
        theory = dict(user='不要看我的八字，只解释原理',assistant='上轮原理',insights={'point':'私有备注'})
        self.reply('再举例。',question='按照刚才的理论再展开一点',history=[old,theory])
        self.assertEqual(self.writer['recent'],[{'user':theory['user'],'answer':theory['assistant']}])
        self.assertNotIn('evidence',self.writer)
        self.reply('已回到盘。',question='回到原局继续看我的命盘',history=[old,theory])
        self.assertIn('charts',self.writer['evidence'])

    def test_recheck_inherits_trial_and_date_followup_keeps_civil_day(self):
        old = dict(user='第一档减量是多少？',assistant='第一档',insights={})
        self.reply('复核。',question='请复核这一档',history=[old])
        self.assertIn('draft',self.writer)
        self.assertIn('日支复核',self.writer['evidence']['charts'][0]['gx']['natal'])
        old['user'] = '看2028年3月1日'
        q = '那天晚上八点的流时呢？'
        self.reply('流时。',question=q,history=[old])
        self.assertEqual(self.writer['evidence']['clock']['at'],'2028-03-01T20:00:00+08:00')
        self.assertIn('限制',dao._calendar(q,[],NOW)[1])
        self.assertEqual(dao._calendar('今天晚上八点', [old], NOW)[1]['时点'],'2026-12-11T20:00:00+08:00')

    def reply(self, answer, *, note=None, people=None, question=Q, history=None, texts=S):
        def speak(system, body, purpose, publish):
            self.writer=body
            publish(answer[:3])
            publish(answer[3:])
        def annotate(system, body, purpose):
            self.assertEqual(purpose,'routing')
            if isinstance(note,Exception):
                raise note
            return note or {}
        with patch.object(dao,'model_text',side_effect=speak), patch.object(dao.advisory,'model_json',side_effect=annotate), \
             patch.object(dao.classics_search,'retrieve',return_value=texts):
            pair=people and len(people)==2
            return dao.answer(people or [P], 'pair' if pair else 'basic', 'partners' if pair else 'general',
                              question,history or [],NOW,ZONE)

    def test_clock_quote_and_note_distinct(self):
        note={'kind':'补充条件', 'quote':'不能凭半合就说已经化水', 'point':'不能直接断化。'}
        answer=self.reply('仅核位置。〖引1〗。', note=note)
        self.assertEqual(answer['citations'],[{'book':'示例篇','chapter':'示例章'}])
        self.assertIn('甲乙同看',answer['assistant'])
        self.assertEqual(answer['insights']['quote'], note['quote'])
        self.assertEqual(answer['insights']['status'],'待复核')
        self.assertEqual(answer['evidence']['references'][0]['id'],'ref1')
        self.assertEqual(answer['evidence']['display']['clock']['pillars']['day'],'己未')
        self.assertNotIn('甲乙同看',json.dumps(answer['evidence'],ensure_ascii=False))
        month = answer['evidence']['display']['charts'][0]['month_stages']
        self.assertEqual([month[s] for s in '丙庚己'], ['胎','死','绝'])
        self.assertNotIn('private alias',str(self.writer))
        self.assertNotIn('hidden place',str(self.writer))

    def test_unverified_quote_or_classification_failure_does_not_lose_message(self):
        result=self.reply('按亥中壬水讨论。〖引666〗。',note=Fault(502,'model_response','invalid'))
        self.assertEqual(result['assistant'],'按亥中壬水讨论。')
        self.assertEqual(result['citations'],[])
        self.assertEqual(result['insights']['kind'],'未分类')
        result=self.reply('先谈位置。',note={'quote':'与原文不符','point':'别人的观点'})
        self.assertIn(result['insights']['quote'],Q)
        self.assertNotEqual(result['insights']['quote'],'与原文不符')
        self.assertNotIn('point',result['insights'])

    def test_year_and_month_follow_up_are_user_grounded(self):
        history=[dict(user='先看2028年的水局',assistant='旧答按2031年考虑。',insights={})]
        result=self.reply('分开讨论。',question='那逐月看看流月？',history=history)
        e=self.writer['evidence']
        self.assertNotIn('clock',e)
        self.assertIsNone(e['charts'][0]['gx']['flow'])
        self.assertIn('戊申',result['evidence']['display']['target'])
        self.assertIn('十二流月',result['evidence']['display']['target'])
        self.assertEqual(self.writer['recent'][0]['user'],history[0]['user'])

    def test_continued_qualification_and_return_to_now(self):
        previous=[{'user':'看2028年财星。', 'assistant':'先看子辰。','insights':{}}]
        current=self.reply('分开看。',question='我补充一点，这个条件还要看制化。',history=previous)
        self.assertIn('戊申',current['evidence']['display']['target'])
        current=self.reply('重看。',question='刚才聊完了，现在看此刻。',history=previous)
        self.assertFalse(current['evidence']['display']['target'])
        self.assertEqual(current['evidence']['clock']['pillars']['day'],'己未')

    def test_own_method_filters_other_cells_and_respects_named_book(self):
        chart=[dict(pillars=P['pillars'],gx={'source':{'段号':'F01'}})]
        with patch.object(dao.classics_search,'retrieve',return_value={'gx-F01-hash-己子':S['ref1'],**S}) as fn:
            rows,_=dao._sources('喜用怎么取，请给原文',chart)
            self.assertEqual(list(rows),['gx-F01-hash-己子'])
            self.assertIn('己土生于子月',fn.call_args.args[0])
            dao._sources('请以《子平真诠》讲喜用',chart)
            self.assertIn('子平真诠',fn.call_args.args[0])

    @skipUnless((ROOT/'matching/study.py').exists(),'需安装双人独立算核')
    def test_two_directions_and_no_fake_hour(self):
        pair=[P,dict(P,pillars='甲子 癸酉 戊辰 戊午'.split(),gender='female')]
        e=self.reply('两边分开。',people=pair,question='合盘差异？')['evidence']
        self.assertEqual(len(e['pair']['directions']),2)
        self.assertEqual(len(e['pair_at']['directions']),2)
        self.assertEqual(e['pair']['directions'][0]['day_role'],'劫财')
        pair[1]['pillars'].pop()
        e=self.reply('不知时柱。',people=pair,question='合盘差异？')['evidence']
        self.assertEqual(e['display']['samples'],13)
        self.assertNotIn('pair_at',e)
        self.assertIsNone(e['display']['charts'][1]['natal'])
        pair[0] = dict(P, pillars=P['pillars'][:3])
        reply=self.reply('再看其余柱。',people=pair,question='双方的日干呢？')
        self.assertTrue(reply['assistant'].startswith(self.writer['opening']))
        self.assertIn('以甲方日主己看乙方日干戊，是劫财',reply['assistant'])
        roles = next(d['source_pillars'] for d in reply['evidence']['pair']['directions']
                     if d['receiver'] == '甲方')
        self.assertEqual(list(roles), ['年柱甲子','月柱癸酉','日柱戊辰'])
        self.assertEqual(roles['年柱甲子']['明干'], '甲正官')
        self.assertEqual(roles['日柱戊辰']['明干'], '戊劫财')
        self.assertIn('169种时柱组合',reply['assistant'])
        pair[0] = dict(P, pillars='壬子 癸卯 甲寅 丙寅'.split())
        reply=self.reply('分清方向。',people=pair,question='两边都一样吗？')
        self.assertIn('以乙方日主戊看甲方日干甲，是七杀',reply['assistant'])
        self.assertIn('以甲方日主甲看乙方日干戊，是偏财',reply['assistant'])


class EvidenceSelection(TestCase):
    def test_measurement_scope_agrees_with_writer_on_followups(self):
        old = [{'user':'只看时点的减量数据'}]
        e = dao.evidence([P],'basic','general','',[],NOW,ZONE)
        for q, history, label in [('那第二档减量呢？',old,'时点'),('叠加后第二档减量是多少？',[],'时点'),
                                  ('当前只看本命第二档减量。',old,'本命'),('那第二档减量呢？',old+[{'user':'只看原局'}],'本命')]:
            self.assertTrue(dao._measure_opening(e,q,history).startswith(label+'第2档'))
            gx = dao._writer_evidence(e,q,history)['charts'][0]['gx']
            self.assertEqual(bool(gx['flow']),label=='时点')

    def test_sensitivity_does_not_mix_window_and_slope(self):
        person = dict(P,pillars='戊寅 丙辰 丙戌 壬辰'.split())
        e = dao.evidence([person],'basic','general','怎么理解敏感度？',[],NOW,ZONE)
        line = dao._measure_opening(e,'把首次变判和敏感度一起总结一下。')
        for word in ('第5档首次变判','第7档的|差|/界最小','接近1的档，是第5档','第1到2档的绝对斜率最大'):
            self.assertIn(word, line)
        line = dao._measure_opening(e,'总结敏感度', [{'user':'加入流月'}])
        self.assertIn('本命第',line)
        self.assertIn('时点第',line)

    def test_verdict_change_is_not_a_sign_reversal(self):
        person = dict(P,pillars='戊寅 丙辰 丙戌 壬辰'.split())
        e = dao.evidence([person],'basic','general','',[],NOW,ZONE)
        q = '撤去别处同干前后的判词是什么？'
        self.assertIn('只变判，未发生正负翻向', dao._measure_opening(e,q))
        seat = e['charts'][0]['gx']['natal']['日支复核']
        seat.update(在场判='负',撤下判='正',同干撤下翻向=True)
        self.assertTrue(dao._measure_opening(e,q).endswith('。正负翻向。'))
        seat.update(在场判='疑',撤下判='疑',同干撤下翻向=False)
        self.assertIn('判词相同',dao._measure_opening(e,q))

    def test_measurement_keeps_full_archive(self):
        e = dao.evidence([P],'basic','general','只看本命自坐',[],NOW,ZONE)
        narrow = dao._writer_evidence(e,'只看本命自坐',[])
        self.assertNotIn('日支复核',narrow['charts'][0]['gx']['natal'])
        self.assertIsNone(narrow['charts'][0]['gx']['flow'])
        full = dao._writer_evidence(e,'看第二档减量',[])
        self.assertIn('日支复核',full['charts'][0]['gx']['natal'])
        self.assertIn('2/16',dao._measure_opening(e,'看第二档减量'))
        self.assertIn('别处同干',dao._measure_opening(e,'撤去前后有什么判词？'))
        self.assertIsNotNone(e['charts'][0]['gx']['flow'])
        self.assertEqual(dao._measure_opening(e,'撤掉冲可以解释净效用？'),'')
        self.assertEqual(dao._measure_opening(e,'你觉得我敏感吗？这盘怎么看？'),'')

    def test_calendar_windows_keep_observation_date_without_importing_current_flow(self):
        q = '公历十二月已经换到丑月了吗？'
        e = dao.evidence([P],'basic','general',q,[],NOW,ZONE)
        writer = dao._writer_evidence(e,q,[])
        self.assertNotIn('clock',writer)
        self.assertEqual(writer['observed_at'],e['clock']['at'])

    def test_explicit_moment_and_requested_utility(self):
        for question in ('明天上午10点如何？','2026年12月14日18:30怎么看？'):
            e=dao.evidence([P],'basic','general',question,[],NOW,ZONE)
            writer=dao._writer_evidence(e,question,[])
            self.assertTrue(writer['clock']['specified'])
            self.assertEqual(writer['charts'][0]['layers'],e['charts'][0]['layers'])
            self.assertTrue(writer['charts'][0]['gx']['flow'])
        q='本命总效用J是多少？'
        e=dao.evidence([P],'basic','general',q,[],NOW,ZONE)
        self.assertIn('总效用J',dao._writer_evidence(e,q,[])['charts'][0]['gx']['natal'])

    @skipUnless((ROOT/'matching/study.py').exists(),'需安装双人独立算核')
    def test_natal_and_timed_pair_values_are_not_exchanged(self):
        q='只看时点，两边对照差分别多少？'
        partner=dict(P,pillars='甲子 癸酉 戊辰 戊午'.split(),gender='female')
        e=dao.evidence([P,partner],'pair','team',q,[],NOW,ZONE)
        both=dao._pair_opening(e,'列两边各自的基准和差值',False)
        stems=dao._pair_opening(e,'另一个人的透干也算吗？',False)
        self.assertIn('甲方已知本命明干丙庚己癸',stems)
        self.assertIn('乙方已知本命明干甲癸戊戊',stems)
        self.assertIn('日支亥藏壬甲',stems)
        for question,layer in [(q,'pair_at'),(q.replace('时点','本命'),'pair')]:
            line=dao._pair_opening(e,question,False)
            for row in e[layer]['directions']:
                self.assertIn(f"{row['delta']:+.5g}",line)
                self.assertIn(f"{row['rotation']:+.5g}",both)
            self.assertNotIn('本命' if layer=='pair_at' else '该时点',line)
        for question in ('请给双方的敏感度区间','此刻双方哪一方更受益'):
            w=dao._writer_evidence(e,question,[])
            self.assertIn('sensitivity',w['pair_at']['directions'][0])
            self.assertIn('sensitivity',w['pair']['directions'][1])
        for request in ('只看原局，列两边对照差值', '当前只看本命，列两边对照差值'):
            facts = dao._writer_evidence(e, request, [])
            self.assertNotIn('pair_at', facts)
            self.assertTrue(all(c['layers'] is None for c in facts['charts']))
            self.assertNotIn('该时点', dao._pair_opening(e, request, False))
        facts = dao._writer_evidence(e, q, [])
        self.assertIn('fit', facts['pair_at']['directions'][0])
        self.assertNotIn('fit', facts['pair']['directions'][0])
        self.assertIn('source_pillars', facts['pair']['directions'][0])
        for change, natal in (('我刚才说只看本命，现在改为只看时点', False), ('不只看本命，流时也要列', True)):
            request = change + '，列双方的对照差值'
            facts = dao._writer_evidence(e, request, [])
            line = dao._pair_opening(e, request, False)
            self.assertIn('delta', facts['pair_at']['directions'][0])
            self.assertIn('该时点', line)
            self.assertEqual('delta' in facts['pair']['directions'][0], natal)
            self.assertEqual('本命' in line, natal)
