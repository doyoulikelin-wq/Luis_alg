"""Synthetic answers. The projection never asks a model to rewrite a reading."""
import json
import unittest
from unittest.mock import patch

import dialogue_view
import image_chart


PROFILE = {'hour_known': True, 'pillars': dict(year='己卯', month='丙子', day='戊午', hour='戊午'),
           'birthplace': '地址不应展示', 'gender': 'female'}
IMAGE = {'charts': [{'index': 1, 'pillars': ['庚辰', '壬午', '戊申', None], 'name': '不会传出'}],
         'selected': 1}
LEAD = '先把能独立做主的部分分出来，再决定是否接下这个项目。'
WORK = '先谈清楚你能决定什么。\n\n月支子与日支午相冲，不能只看一头。[1]'
LOVE = '有分歧时先约好时间，再坐下来聊。'
TEXT = f'{LEAD}\n\n事业：{WORK}\n\n感情\n{LOVE}'


def read(question, detail=TEXT, **options):
    return dialogue_view.build(question, LEAD, detail, 'tianji', profile=PROFILE, **options)


class DialogueViewTests(unittest.TestCase):
    def test_self_chart_reuses_natal_facts_and_original_sections(self):
        view = read('请全面分析我的八字。')
        self.assertEqual((view['version'], view['layout_kind']), (1, 'full_chart'))
        self.assertEqual((view['summary'], view['body']), (LEAD, TEXT))
        self.assertEqual(view['sections'], [
            {'title': '事业', 'summary': '先谈清楚你能决定什么。', 'body': WORK},
            {'title': '感情', 'summary': LOVE, 'body': LOVE}])
        self.assertEqual(view['chart']['source'], 'profile')
        pillars = view['chart']['pillars']
        self.assertEqual(pillars['day']['stem']['ten_god'], '日主')
        self.assertEqual(pillars['year']['stem']['ten_god'], '劫财')
        self.assertEqual([s['ten_god'] for s in pillars['day']['hidden_stems']], ['正印', '劫财'])
        self.assertNotIn('地址不应展示', json.dumps(view, ensure_ascii=False))

    def test_absent_time_never_uses_a_stale_fourth_pillar(self):
        view = dialogue_view.build('看看我的八字', LEAD, TEXT, 'tianji',
                                   profile=dict(PROFILE, hour_known=False))
        self.assertFalse(view['chart']['hour_known'])
        self.assertEqual(set(view['chart']['pillars']), {'year', 'month', 'day'})

    def test_long_and_conditional_sections_stay_intact_without_misleading_summaries(self):
        long = ('你在项目里能决定什么，和你最后要为哪些结果负责，要一起问清楚。'
                '对方愿意把资源和时限写进约定，再谈要不要换岗，才有比较的依据。'
                '这一点在多人共事、交接频繁的时候格外重要，先拿一个小项目看看分工能不能兑现。')
        self.assertGreater(len(long), 85)
        caveat = '可以先试一周。\n\n但如果下周还要继续值班，就先不要答应。'
        body = f'{LEAD}\n\n事业：{long}\n\n家庭：{caveat}\n\n感情\n{LOVE}'
        view = read('解读一下我的命盘', body)
        self.assertEqual(view['layout_kind'], 'full_chart')
        work, home, love = view['sections']
        self.assertEqual([s['body'] for s in (work, home, love)], [long, caveat, LOVE])
        self.assertNotIn('summary', work)
        self.assertNotIn('summary', home)
        self.assertEqual(love['summary'], LOVE)
        self.assertEqual(view['body'], body)
        for tail in ('只有对方先支付定金，才能接。', '项目有变，不能只看收益，要暂停。',
                     '月令只是这次判断的依据之一。\n\n但是对方不肯签字就先别接。'):
            scoped = body.replace(caveat, '可以接。\n\n' + tail).replace(LEAD, long)
            expanded = read('解读一下我的命盘', scoped)
            self.assertEqual(expanded['intro'], long)
            self.assertNotIn('summary', expanded['sections'][1])
            self.assertTrue(expanded['sections'][1]['body'].endswith(tail))

    def test_confirmed_picture_can_be_overviewed_without_claiming_ownership(self):
        for q in ('这是我朋友的盘，分析一下', '帮我看看这张图的八字'):
            with self.subTest(question=q):
                view = read(q, chart=IMAGE, kind='image')
                self.assertEqual(view['layout_kind'], 'full_chart')
                self.assertEqual(view['chart']['source'], 'image')
                self.assertNotIn('hour', view['chart']['pillars'])
                self.assertEqual([s['title'] for s in view['sections']], ['事业','感情'])
                self.assertNotIn('chart', read(q, kind='chat') or {})
        self.assertEqual(read('这是我朋友的盘，只看事业', chart=IMAGE)['layout_kind'], 'focused_reading')

    def test_authored_short_headings_keep_their_continuation_paragraphs(self):
        body = (LEAD + '\n\n寒暖如何取舍\n先看当令的气候，再看这股力量有没有根。[1]'
                '\n\n工作上，先把有哪些选择写下来，别急着答应。'
                '\n\n能否互相照应\n有相合的条件，也要分清能不能兑现。'
                '\n\n不能据此认定双方已经形成了固定的相处模式。')
        for question, opts in [('帮我全面分析一下我的八字', {}), ('分析一下', dict(chart=IMAGE, kind='image'))]:
            with self.subTest(question=question):
                view = read(question, body, **opts)
                self.assertEqual(view['layout_kind'], 'full_chart')
                sections = view['sections']
                self.assertEqual([s['title'] for s in sections], ['寒暖如何取舍', '能否互相照应'])
                self.assertEqual(view['intro'] + ''.join('\n\n' + s['title'] + '\n' + s['body'] for s in sections), body)
                self.assertEqual(view['body'], body)
                self.assertNotIn('summary', sections[1])
        self.assertNotIn('sections', read('按我的命盘看事业', body))
        self.assertNotIn('sections', read('只看这张图的感情', body, chart=IMAGE, kind='image'))
        mixed = read('分析我的八字', body + '\n\n家庭：' + LOVE)
        self.assertEqual([s['title'] for s in mixed['sections']], ['寒暖如何取舍','能否互相照应','家庭'])

    def test_free_headings_require_multiple_blocks_of_prose(self):
        for text in ('远山浮暮色\n归鸟入林间。\n\n溪桥留晚照\n斜月上窗前。',
                     '风雨一声秋\n水深如许，孤舟依旧未归来。\n\n岸草复青青\n人去楼空，明月照着柳枝还。',
                     f'第一项\n{LEAD}\n\n第二项\n{LEAD}',
                     '事业\n第一、先想清楚。\n第二、再打算。\n\n感情\n第一、别着急。\n第二、慢慢来。',
                     '可做的事\n一、把还没确定的事情列出来，明天再决定。\n\n注意的事\n二、仔细检查合同上写好的每一条约定。',
                     '可做的事\n先把手边的文件都收起来。\n再问清要求。\n\n注意的事\n确认一下交接的约定是否清楚。\n再回话。',
                     '第一部分\n两方面都要看清楚，别急着只挑一个。\n第二部分\n工作与生活也要留出一定的余地。',
                     '只有一节\n这段有两句话。这样也不该自动分成两节。\n\n这只是一个普通的补充段落。'):
            with self.subTest(text=text):
                view = read('请分析我的八字', text)
                self.assertEqual(view['layout_kind'], 'focused_reading')
                self.assertNotIn('sections', view)

    def test_selected_image_is_the_only_source_even_on_followup(self):
        chart = {'charts': [*IMAGE['charts'], {'index': 2, 'pillars': ['甲子','丙寅','乙巳','庚辰']}],
                 'selected': 1}
        view = read('只谈事业呢？', chart=chart)
        self.assertEqual(view['layout_kind'], 'focused_reading')
        self.assertNotIn('sections', view)
        card = view['chart']
        self.assertEqual((card['source'], card['index'], card['hour_known']), ('image', 1, False))
        self.assertNotIn('image_index', card)
        self.assertNotIn('hour', card['pillars'])
        self.assertNotIn('不会传出', json.dumps(view, ensure_ascii=False))
        self.assertEqual([(s['stem'], s['ten_god']) for s in card['pillars']['day']['hidden_stems']],
                         [('庚','食神'), ('壬','偏财'), ('戊','比肩')])
        self.assertEqual(read('第二张呢？', chart=dict(chart, selected=2))['chart']['pillars']['day']['ganzhi'], '乙巳')

    def test_two_charts_on_one_image_keep_both_numbers(self):
        chart = {'charts': [dict(IMAGE['charts'][0], image_index=1),
                            {'image_index': 1, 'index': 2, 'pillars': ['甲子','丙寅','乙巳','庚辰']}],
                 'selected': 2}
        view = read('分析一下第二份盘', chart=chart, kind='image')
        self.assertEqual(view['layout_kind'], 'full_chart')
        self.assertEqual((view['chart']['image_index'], view['chart']['index']), (1, 2))
        self.assertEqual(view['chart']['pillars']['hour']['ganzhi'], '庚辰')
        self.assertEqual(read('只讲月令', chart=chart)['layout_kind'], 'focused_reading')
        self.assertIsNone(read('另一方向呢？', chart=dict(chart, paired=True)))

    def test_verified_solo_selection_after_pairing_keeps_the_image_card(self):
        chart = image_chart.extract(dict(image_kind='bazi_chart', charts=[
            dict(image_index=1, pillars=['庚辰', '壬午', '戊申', None]),
            dict(image_index=2, pillars=['甲子', '丙寅', '癸卯', None])]), 2)
        image_chart.choose(chart, '请把这两张图合盘')
        self.assertIsNone(read('那事业呢？', chart=chart, kind='image'))
        for question in ('我不想合盘，只看第二张的事业', '请结合盘面分析事业',
                         '第二张不要跟我合盘，只看他的财运'):
            with self.subTest(question=question):
                self.assertEqual(len(image_chart.choose(chart, question)), 1)
                view = read(question, '这次不合盘。两人合作时，先把自己的职责写清楚。', chart=chart, kind='image')
                self.assertEqual(view['layout_kind'], 'focused_reading')
                card = view['chart']
                self.assertEqual((card['source'], card['index'], card['image_index']), ('image', 2, 2))
                self.assertEqual(card['pillars']['day']['ganzhi'], '癸卯')
        self.assertIsNone(read('两张图合盘', chart=chart, kind='image'))
        self.assertIsNone(read('那事业呢？', chart=dict(chart, pair_scene='general'), kind='image'))
        self.assertIsNone(read('请结合盘面分析事业', '方向分各占一半。', chart=chart, kind='image'))
        self.assertIsNone(read('我不想合盘，只看第二张的事业', chart=dict(chart, selected=None), kind='image'))
        self.assertIsNone(read('我不想合盘，只看第二张的事业'))

    def test_ambiguous_or_invalid_photo_never_falls_back_to_the_profile(self):
        for chart in ({}, dict(IMAGE, selected=None), dict(IMAGE, selected=True), dict(IMAGE, selected=2),
                      dict(IMAGE, charts=IMAGE['charts'] * 2),
                      {'selected': 1, 'charts': [{'index': 1, 'pillars': ['庚辰','壬午','戊申','甲丑']}]}):
            with self.subTest(chart=chart):
                self.assertNotIn('chart', read('看看我的八字', chart=chart) or {})
        self.assertNotIn('chart', read('请分析我的八字', kind='image') or {})

    def test_declining_own_chart_preserves_only_a_verified_single_image_reading(self):
        question = '别用我的八字，只看他的事业。'
        for q in (question, '不用我的八字，那他今年的事业呢？', '不要用我自己的命盘，只看她的财运。'):
            with self.subTest(question=q):
                view = read(q, chart=IMAGE, kind='image')
                self.assertEqual(view['layout_kind'], 'focused_reading')
                card = view['chart']
                self.assertEqual((card['source'], card['index']), ('image', 1))
                self.assertEqual(card['pillars']['day']['ganzhi'], '戊申')
                self.assertNotIn('hour', card['pillars'])
                self.assertNotIn('戊午', str(view))
        for chart in (None, dict(IMAGE, selected=None), dict(IMAGE, pair_scene='general')):
            self.assertIsNone(read(question, chart=chart, kind='image'))
        self.assertIsNone(read(question))
        for task in ('', '陪我聊聊', '把这段话翻译成英文', '只抄图中文字', '只看两张图的合盘', '不看盘了'):
            with self.subTest(task=task):
                self.assertIsNone(read('别用我的八字，' + task, chart=IMAGE, kind='image'))

    def test_profile_is_not_a_default_even_when_answer_mentions_the_same_pillars(self):
        for question in ('请分析我朋友的命盘', '帮我看看他的工作', '别用我的档案，分析这张盘', '八字是什么意思？',
                         '我的八字里十神是什么意思？', '翻译“分析我的八字”', '如果我说看看我的八字呢？',
                         '朋友说要看看我的八字', '丙子月戊午日，怎么看？', '接着说', '看看这张图'):
            with self.subTest(question=question):
                self.assertNotIn('chart', read(question, '丙子月，戊午日。') or {})
        for kind in ('feng_shui', 'mechanism', 'shape', 'city', 'ripple'):
            self.assertNotIn('chart', read('看看我的八字', kind=kind) or {})
        for profile in (None, dict(PROFILE, date_known=False), dict(PROFILE, pillars={'day':'戊午'})):
            view = dialogue_view.build('看看我的八字', LEAD, TEXT, 'tianji', profile=profile)
            self.assertNotIn('chart', view or {})

    def test_topic_and_prose_are_not_inferred_from_punctuation(self):
        view = read('按我的八字看事业', TEXT)
        self.assertEqual(view['layout_kind'], 'focused_reading')
        self.assertEqual(view['chart']['source'], 'profile')
        self.assertNotIn('sections', view)
        for body in ('先听听你怎么想。\n\n选项：甲。\n\n备选：乙。', '“事业：你说了算。感情：听听他的。”',
                     '眼下可以接。\n\n但如果范围没变，就先不要接。', '先谈好再说，' * 18 + '再决定。'):
            view = read('看看我的命盘', body)
            self.assertEqual(view['body'], body)
            self.assertNotIn('sections', view)
            self.assertNotIn('先把能独立', view.get('summary', ''))
            self.assertNotEqual(view.get('summary'), '眼下可以接。')

    def test_only_complete_original_prose_and_visible_citations_are_projected(self):
        body = f'**{LEAD}**\n\n事业上，先谈边界。[1]\n\n感情方面，先谈需求。'
        view = read('分析一下我的八字', body)
        self.assertEqual(view['body'], body.replace('**', ''))
        self.assertEqual(view['sections'][0]['body'], '事业上，先谈边界。[1]')
        self.assertTrue(all(view['body'].count(s['summary']) == 1 for s in view['sections']))
        incomplete = read('分析一下我的八字', body.replace('先谈边界。', '如果谈不拢，'))
        self.assertNotIn('summary', incomplete['sections'][0])
        self.assertEqual(incomplete['sections'][1], view['sections'][1])

    def test_no_empty_structure_or_pair_explanation(self):
        for args in [('请分析我的八字','',' ', 'tianji'), ('分析我的八字', '。。。', '[1]', 'tianji'),
                     ('今天吃什么', '吃面。', None, 'renli'),
                     ('继续说', LEAD, '甲对乙 70 分，乙对甲 60 分。', 'tianji'),
                     ('请给我们合个盘', LEAD, TEXT, 'tianji'), ('继续说', LEAD, '方向分各占一半。', 'tianji')]:
            self.assertIsNone(dialogue_view.build(*args, profile=PROFILE))

    def test_story_is_an_optional_separate_attachment(self):
        question = '今天摔了一跤，有什么说法？'
        answer = '这件事本身预示不了祸福。'
        for mode in ('renli', 'tianji'):
            view = dialogue_view.build(question, answer, None, mode, profile=PROFILE)
            self.assertEqual((view['layout_kind'], view['body']), ('lore_note', answer))
            self.assertTrue(view['lore_card']['source'])
            self.assertNotIn('chart', view)
            self.assertNotIn('sections', view)
        with patch('dialogue_view.light_dialogue.lore', return_value={'title': '缺出处', 'body': '未核验'}):
            self.assertIsNone(dialogue_view.build(question, answer, None, 'renli'))
        self.assertIsNone(dialogue_view.build(question, answer, None, 'renli', kind='image'))
        self.assertIsNone(dialogue_view.build('请翻译这句话：' + question, answer, None, 'renli'))
