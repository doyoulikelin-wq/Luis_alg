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
ROOT=Path(os.environ.get('GUIGUI_RELATIONS_ROOT','/opt/guigui/relations'))


class Dialogue(TestCase):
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
        self.assertNotIn('quote',result['insights'])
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
