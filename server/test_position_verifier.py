import unittest

from position_verifier import check_sentence, issue


THREE = ['丁酉', '庚戌', '辛卯']


class PositionTests(unittest.TestCase):
    def test_unanimity_requires_two_equal_verdicts(self):
        votes = {'五项复核':{'食神':'忌','七杀':'忌'}, 'K5':{'食神':'待核','七杀':'忌'}}
        checks = {'natal_verdicts':votes}
        for text in ('两种取法对食神本身都判忌。','食神在两种方法中均为忌神。'):
            result = check_sentence(text, checks)
            self.assertIn('五项复核为忌', result)
            self.assertIn('第二种取法为待核', result)
        for text in ('七杀按两种取法都为忌。','你说两法对食神都判忌。','如果两法对食神都判忌呢？',
                     '流年食神两法都判忌。','两种方法对日支食神都判忌。','食神生财。'):
            self.assertIsNone(check_sentence(text, checks))
        self.assertIsNone(check_sentence('两种取法对食神都判忌。',{}))

    def test_element_alone_does_not_determine_polarity(self):
        for claim, facts in (
            ('火对辛金是七杀。', '丙火为正官，丁火为七杀'),
            ('对辛金日主而言，木为正财。', '甲木为正财，乙木为偏财'),
            ('水是你的食神。', '壬水为伤官，癸水为食神'),
            ('土对你来说就是偏印。', '戊土为正印，己土为偏印'),
            ('金为比肩。', '庚金为劫财，辛金为比肩'),
        ):
            with self.subTest(claim=claim):
                self.assertIn(facts, issue(claim, THREE) or '')
        self.assertIn('丙火为七杀，丁火为正官', issue('火对庚是正官。', ['甲子', '庚午', '庚子']))
        for claim in (
            '丁火对辛金是七杀。', '阴火是七杀。', '若丁火透出，火对辛金是七杀。',
            '年干丁火，是七杀。', '火对辛金是官杀。', '火是正官、七杀。', '火对辛金是正官和七杀。',
            '火对辛金是七杀，指的是丁火。', '火对辛金是七杀的来源。', '火对庚金是七杀。',
            '你说火是七杀。', '“火对辛金是七杀”。', '火对辛金不是七杀。', '火对辛金是七杀，这说法不对。',
            '若真往火走，火对辛金是七杀吗？', '若真往火走，丁火对辛金是七杀。',
        ):
            with self.subTest(claim=claim):
                self.assertIsNone(issue(claim, THREE))
                self.assertIsNone(check_sentence(claim, {'pillars': THREE}))

    def test_known_positions(self):
        for claim, fact in (
            ('你是庚金日主。', '日主为辛'), ('日主为丁火', '日主为辛'),
            ('年干壬水', '年干为丁'), ('本命月柱为辛酉', '月柱为庚戌'),
            ('日支为子', '日支为卯'), ('月令戌的本气是辛金', '本气为戊'),
            ('丑中本气为癸', '本气为己'), ('月支本气为丁', '本气为戊'),
            ('月干庚金是比肩', '对日主辛为劫财'), ('月干透正官', '劫财'),
            ('庚为比肩', '劫财'), ('年干正官透出', '七杀'),
            ('辛金有根，**比肩也透在月干**，底气足。', '月干为庚'),
            ('月干庚自坐长生', '自坐戌'), ('日主自坐帝旺', '自坐卯'), ('丙火在辰为墓', '冠带'),
            ('壬见辰冠带', '墓'), ('日主辛临卯为病', '绝'),
        ):
            with self.subTest(claim=claim):
                self.assertIn(fact, issue(claim, THREE) or '')
        self.assertIn('时干为己', issue('时干是丁', THREE + ['己丑']))

    def test_hidden_stems_are_checked_at_the_stated_position(self):
        pillars = ['甲午', '庚午', '辛卯']
        for claim, fact in (
            ('月干庚金（比肩），底气足。', '劫财'),
            ('月干庚，是比肩。', '劫财'),
            ('月柱天干透庚金比肩。', '劫财'),
            ('午透丙。', '丁（七杀）'),
            ('午中藏丁、己、丙。', '己（偏印）'),
            ('月支午本气丁正官。', '七杀'),
            ('日支午藏丁。', '日支为卯'),
            ('年支是甲。', '年支为午'),
            ('月干是午。', '月干为庚'),
            ('庚金透在年干。', '年干为甲'),
            ('两个午分别在年支和日支。', '日支为卯'),
            ('月支、日支都是午。', '日支为卯'),
            ('年日两支同为午。', '日支为卯'),
            ('日主甲见子为沐浴。', '日主为辛'),
            ('月干庚见日支午为沐浴。', '日支为卯'),
            ('月干庚自坐子为死。', '月支为午'),
            ('时干甲临子为沐浴。', '时柱未知'),
        ):
            with self.subTest(claim=claim):
                self.assertIn(fact, issue(claim, pillars) or '')
        for claim in (
            '月干庚金（劫财），年支和月支都是午。', '午中藏丁、己。', '午中藏丁七杀、己偏印。',
            '年支午本气为丁，月支午藏己。', '午透丁。', '月干庚见年支午为沐浴。',
            '若午透丙，另论。', '午透丙的说法不准确。', '“午透丙”出自哪里？',
            '朋友的月支午藏丙。', '6月5日，日干甲。', '两个午分别在年支和月支。', '原文写道，午透丙。', '时支未定，月支午藏丙。',
        ):
            with self.subTest(claim=claim):
                self.assertIsNone(issue(claim, pillars))
        self.assertIn('未见丁', issue('午透丁。', pillars + ['己丑']))
        self.assertIsNone(issue('午透丁。', pillars + ['丁酉']))

    def test_unknown_hour(self):
        for claim in ('时干是甲', '时柱庚寅', '时支为子水', '时支未。', '正官透在时干',
                      '时柱没排，只影响这些往不往外显。', '时柱未知只影响这些会不会更往外观上显。',
                      '时辰仅会决定表达方式。'):
            with self.subTest(claim=claim):
                self.assertIn('时柱未知', issue(claim, THREE) or '')

    def test_correct_or_out_of_scope(self):
        for claim in (
            '年柱丁酉，年干丁火七杀，劫财透在月干，辛金日主。', '日支卯本气乙，戌本气为戊。',
            '丙见辰为冠带，壬见辰为墓。', '日主自坐绝。', '你月干庚是劫财，不是比肩。',
            '月干并非比肩。', '比肩也透在月干？', '假如换个盘，月干是甲。', '若生在子时，时支为子。',
            '难道月干是正官？', '他年干乙，月干甲。', '朋友问，月干是比肩。',
            '流月庚子，月支为子。', '今年是丙午，年干丙。', '这个月，月柱庚子。', '正月，月柱是壬寅。',
            '“比肩也透在月干”这个说法不对。', '> 月干是比肩', '更正一下，月干是比肩这句有误。',
            '时柱会影响外显程度。', '时柱不只影响外显。', '时支未确定。', '时支未知。',
            '时柱只影响外显的说法站不住。', '月干比肩的情形不适用。', '月干是比肩还是劫财。',
            '日主偏弱。', '月干甲乙木都可讨论。', '月干是甲的话，结论会变。',
        ):
            with self.subTest(claim=claim):
                self.assertIsNone(issue(claim, THREE))
        self.assertIsNone(issue('时柱己丑，时干己土。', THREE + ['己丑']))
        self.assertIsNone(issue('时柱己丑。', ['甲子']))
        self.assertIsNone(issue('月干比肩。', THREE + ['未知']))

    def test_all_stem_pairs(self):
        # For each day stem, advance through the five elements, same polarity first.
        roles = '比肩 劫财 食神 伤官 偏财 正财 七杀 正官 偏印 正印'.split()
        stems = '甲乙丙丁戊己庚辛壬癸'
        for i, day in enumerate(stems):
            for j, month in enumerate(stems):
                pillars = ['甲子', month + '子丑'[j % 2], day + '子丑'[i % 2]]
                index = (j // 2 - i // 2) * 2 + (j - i) % 2
                correct = roles[index]
                wrong = roles[(index + 1) % 10]
                with self.subTest(day=day, month=month):
                    self.assertIsNone(issue(f'月干{month}为{correct}', pillars))
                    self.assertIn(correct, issue(f'月干{month}为{wrong}', pillars) or '')


class AnswerChecks(unittest.TestCase):
    def test_conditional_transformation_keeps_both_polarities_before_stream(self):
        from advisory import CitedProse
        body = '若真往火走，火对辛金是七杀，那层含义会从财的柔性变成标准和压力；现在只能当作一条待验证的路线，不能当结论。'
        for streaming in (False, True):
            chunks = []
            writer = CitedProse({}, [], {}, chunks.append if streaming else None, '', checks={'pillars': THREE})
            for ch in body:
                writer.feed(ch)
            answer = writer.finish()
            self.assertIn('若真往火走', answer)
            self.assertIn('丙火为正官，丁火为七杀', answer)
            self.assertNotIn('火对辛金是七杀', answer)
            if streaming:
                self.assertEqual(''.join(chunks), answer)

    def test_cross_chart_roles_and_month(self):
        checks={'pair':{'people':[
            {'gender':'female', 'pillars':'甲子 丙寅 戊辰'.split()},
            {'gender':'male', 'pillars':'辛未 癸巳 辛巳 丙申'.split()}]}}
        self.assertIn('伤官', check_sentence('女方戊看男方日干辛，是食神。',checks))
        self.assertIn('癸巳', check_sentence('男方月干乙。',checks))
        self.assertIsNone(check_sentence('甲方日主戊看乙方时干丙，是偏印。',checks))
        self.assertIsNone(check_sentence('若男方月干乙，合盘另看。',checks))

        self.assertIn('日主为戊', check_sentence('甲方日主己看乙方时干丙，是偏印。', checks))
        self.assertIn('日主为辛', check_sentence('甲方日主戊看乙方日主庚，是食神。', checks))
        self.assertIsNone(check_sentence('甲方日主戊看乙方日主辛，是伤官。', checks))
        self.assertIn('时干为丙', check_sentence('甲方日主戊看乙方时干丁，是偏印。', checks))

    def test_pair_self_reading_counts_the_day_separately(self):
        checks = {'pair': {'people': [
            {'pillars': '戊辰 癸亥 丙戌 甲午'.split()},
            {'pillars': '己巳 辛未 辛未 辛卯'.split()}]}}
        text = '另外，乙自读那三辛是比肩，换到甲方日主看才成正财；来源方自读与受方读要分开。'
        self.assertEqual(check_sentence(text, checks),
                         text.replace('乙自读那三辛是比肩', '乙方自读时，日干辛是日主，月干、时干的辛为比肩'))
        for claim in ('甲方看乙方三辛都是正财。', '乙自读月干、时干两辛是比肩。', '乙看自己两辛为比肩。',
                      '若乙自读三辛都是比肩，如何算？', '“乙自读三辛都是比肩”有误。'):
            self.assertIsNone(check_sentence(claim, checks), claim)
        checks['pair']['people'][0]['pillars'] = '丙辰 癸亥 丙戌'.split()
        self.assertIn('年干的丙为比肩', check_sentence('甲方看自己两枚丙都是比肩。', checks))

    def test_pair_seat_keeps_other_clauses_and_requires_an_owner(self):
        from advisory import CitedProse
        checks = {'pair': {'people': [
            {'pillars': '戊辰 癸亥 丙戌 甲午'.split()},
            {'pillars': '己巳 辛未 辛未 辛卯'.split()}]}}
        text = '甲生亥月，丙在午为帝旺，不能说无火根；时干甲坐亥长生，偏印生丙。'
        expected = text.replace('时干甲坐亥长生', '甲方时干甲坐午，十二宫为死')
        chunks = []
        writer = CitedProse({}, [], {}, chunks.append, '', checks=checks)
        for char in text:
            writer.feed(char)
        self.assertEqual(writer.finish(), expected)
        self.assertIn('甲方时干甲坐午', check_sentence('甲方生亥月，时干甲坐亥长生。', checks))
        self.assertEqual(''.join(chunks), expected)
        for claim in ('甲坐亥长生。', '时干甲见月支亥长生。', '甲方时干甲坐午为死。', '乙方，时干甲坐亥长生。',
                      '假如换时柱；时干甲坐亥长生。', '不是时干甲坐亥长生。', '流时干甲坐亥长生。'):
            self.assertIsNone(check_sentence(claim, checks), claim)
        checks['pair']['people'][1]['pillars'][3] = '甲子'
        self.assertIsNone(check_sentence('时干甲坐亥长生。', checks))
        self.assertEqual(check_sentence('乙方时干甲坐亥。', checks), '乙方时干甲坐子。')
        checks['pair']['people'][1]['pillars'].pop()
        self.assertIsNone(check_sentence('时干甲坐亥长生。', checks))

    def test_relatives_are_not_the_active_chart(self):
        for claim in ('你父亲的八字里，月支是未。', '说到你姐姐，日主为甲。', '你女儿的盘里，日干为甲。'):
            self.assertIsNone(check_sentence(claim, {'pillars': THREE}), claim)
        for claim in ('你的八字里，月支是未。', '看你的父母宫，月支是未。'):
            self.assertIn('月支为戌', check_sentence(claim, {'pillars': THREE}), claim)

    def test_flow_time_anchors(self):
        checks = {'calendar': {'date': '2026-06-06'}, 'pillars': THREE,
                  'flow': {'year': '丙午', 'day': '甲子', 'hour': '乙丑'}}
        for claim in ('前年，流年为甲辰。', '后年是戊申年，流年天干戊。', '后年，年干是戊。',
                      '明晚，流日为乙丑。', '今晚，流时为亥。', '上午，流时是辰。',
                      '今天是6月6日，昨天，流日乙丑。', '今日公历是6月6日，流日干支是甲子。'):
            self.assertIsNone(check_sentence(claim, checks), claim)
        for claim, expected in (('今天是公历6月5日。', '6月6日'), ('现在流时是亥。', '乙丑'),
                                ('今天是6月6日，流日是乙丑。', '甲子'), ('流日干支为乙丑。', '甲子'),
                                ('流日干支为甲。', '甲子'), ('今年，流年是戊申。', '丙午')):
            self.assertIn(expected, check_sentence(claim, checks) or '', claim)

    def test_flow_position_and_context(self):
        checks = {'flow': dict.fromkeys(('year', 'month', 'day', 'hour'), '甲子'),
                  'calendar': {'date': '2026-06-06'}}
        for pos in '年月日时':
            for wrong in ('干为子', '地支是甲', '天干乙', '支见午', '柱为庚子', '丙寅'):
                with self.subTest(pos=pos, wrong=wrong):
                    self.assertIn('甲子', check_sentence(f'流{pos}{wrong}。', checks) or '')
            for correct in ('干为甲', '支为子', '天干甲木', '地支子水', '柱为甲子', '甲子'):
                with self.subTest(pos=pos, correct=correct):
                    self.assertIsNone(check_sentence(f'流{pos}{correct}。', checks))
        for claim in (
            '流日干为子？', '假定流日为丙寅。', '流日支为甲的说法不对。', '例如，流日为丙寅。',
            '昨天，流日为丙寅。', '2026-06-04，流日为丙寅。', '6月5日，流日为丙寅。',
            '朋友那边，流日为丙寅。', '他说，今天是6月5日。', '今天是农历五月初五。',
            '「流日干为子」', '> 流日支为甲。', '你说，流日干为子。', '流日干未定。',
        ):
            with self.subTest(claim=claim):
                self.assertIsNone(check_sentence(claim, checks))
        self.assertIsNone(check_sentence('流日支为甲。', {'flow': {'day': '未知'}}))

    def test_calendar_checked_before_stream(self):
        from advisory import CitedProse
        checks={'pillars': THREE, 'flow':{'day':'丁丑'}, 'calendar':{'date':'2026-06-06'}}
        body='月干庚（比肩）。午透丙。流日支申，冲寅。今天是6月5日。若流日为甲子，可以再算。'
        for streaming in (False,True):
            chunks=[]
            writer=CitedProse({},[],{},chunks.append if streaming else None,'',checks=checks)
            for ch in body:
                writer.feed(ch)
            answer=writer.finish()
            self.assertIn('劫财',answer)
            self.assertIn('藏干为丁',answer)
            self.assertNotIn('比肩',answer)
            self.assertNotIn('午透丙',answer)
            self.assertIn('丁丑',answer)
            self.assertIn('6月6日',answer)
            self.assertNotIn('冲寅',answer)
            self.assertIn('若流日为甲子',answer)
            if streaming:
                self.assertEqual(''.join(chunks),answer)

    def test_other_perspective_across_punctuation(self):
        from advisory import CitedProse
        for claim in ['今年是丙午年；年干丙，年支午。','对甲木日主来说，庚为七杀。','以甲为日主，庚为七杀。']:
            for streaming in (False,True):
                chunks = []
                writer = CitedProse({},[],{},chunks.append if streaming else None,'',checks={'pillars':THREE})
                for ch in claim:
                    writer.feed(ch)
                self.assertEqual(writer.finish(),claim)
                if streaming:
                    self.assertEqual(''.join(chunks),claim)

    def test_chat_calendar_preserves_quotes(self):
        from unittest.mock import patch
        import advisory
        reply = '今天是2026年4月5日。你说的“初稿”还在。'
        data = {'route':'chat','question':'今天几月几号？','calendar_now':{'date':'2026-04-06'}}
        def stream(system,body,purpose,send):
            send(reply)
            return reply
        for streaming in (False,True):
            parts = []
            with patch.object(advisory,'model_json',return_value={'answer':reply}), patch('streaming.model_text',side_effect=stream):
                text,_=advisory.compose(data.copy(),{},parts.append if streaming else None)
            self.assertIn('4月6日',text)
            self.assertIn('“初稿”',text)
            if streaming:
                self.assertEqual(''.join(parts),text)
