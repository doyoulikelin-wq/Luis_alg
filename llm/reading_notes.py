"""Y1212 editorial index. Only locators, topics and conditions, never quotations or GX inputs."""

# The ten day headings use the supplier's order. Only six have full position notes.
DAY_HEADINGS = ('正财', '偏财', '正官', '伤官', '比肩', '劫财', '七杀', '正印', '偏印', '食神')
POSITIONS = {'year': 'Y', 'month': 'M', 'day': 'D', 'hour': 'H'}
# Values are questions to check, not assertions about strength, favour or actual events.
SECTIONS = {
    '正财': ('ZC', '财局与喜忌', '身强、财喜、藏干比劫及年月财官', '财喜与劫财位置', '印用、财喜忌与合会对象', '用印及比劫位置待核'),
    '偏财': ('PC', '机会与收支', '早年资源与父辈', '交际与积累', '伴侣处事方式', '身强与晚年积累'),
    '七杀': ('QS', '身强弱、杀旺、食制与印化', '杀旺与喜忌', '身强弱与压力', '喜忌与伴侣压力', '另查印化，食制不能替代'),
    '正官': ('ZG', '规则与责任', '身旺与官力', '喜忌与处事', '约束与分寸', '官喜与身弱分查'),
    '食神': ('SS', '旺衰、喜忌与生财', '旺且喜用', '身强与喜忌', '相处与表达', '须核实枭印夺食'),
    '比肩': ('BJ', '喜忌与同辈', '是否忌且克财', '区分月干与月令', '先辨喜忌，再看合作或竞争', '身弱、喜忌与行运'),
}
# Only the selected person's branch is passed to the model. Other clauses remain shared.
SPECIFIC = {
    'male': {
        'QS-0': '六亲取象为儿子', 'BJ-0': '克财时另查伴侣资源', 'PC-D': '人际与伴侣边界',
        'ZC-Y': '须核实身强、财喜且无比劫克财再看婚后支持', 'ZC-D': '依身强弱、用印及财喜忌看伴侣支持',
        'D01': '伴侣资源', 'D02': '共同消费', 'D03': '家庭支持', 'D08': '配偶协作', 'D09': '配偶助力',
        'G01': '家庭支持与发展', 'G05': '事业与陪伴', 'G06': '踏实与认可', 'G11': '婚期', 'G12': '事业协作',
    },
    'female': {
        'QS-0': '六亲取象为伴侣', 'SS-0': '六亲另取女儿', 'PC-D': '经营分工',
        'QS-M': '须另辨身强弱再看关系节奏与边界', 'QS-H': '关系节奏', 'ZG-M': '依正官喜忌看伴侣相处',
        'D01': '伴侣关怀', 'D03': '家庭角色', 'D04': '须另核羊刃，不据此推定婚变', 'D09': '相处感受',
        'G01': '家庭关系', 'G02': '情感边界', 'G03': '工作主导权与磨合', 'G04': '自主与照顾',
        'G05': '自主与竞争', 'G06': '代际边界', 'G07': '对伴侣的支持', 'G08': '沟通与信任',
        'G09': '持家与信任', 'G10': '交往节奏', 'G11': '初婚磨合', 'G12': '事业与关系节奏',
    },
}
STAGES = ('长生', '沐浴', '冠带', '临官', '帝旺', '衰', '病', '死', '墓', '绝', '胎', '养')


def stage(day_stem, branch):
    # Yin and yang here refer to the day stem, independently of the person.
    i = '甲乙丙丁戊己庚辛壬癸'.index(day_stem)
    branches = '子丑寅卯辰巳午未申酉戌亥'
    distance = branches.index(branch) - branches.index('亥午寅酉寅酉巳子申卯'[i])
    return STAGES[(-distance if i % 2 else distance) % 12]


def references(natal):
    """Index already computed natal facts. A matching heading does not establish its premises."""
    pillars = natal['pillars']
    gender = natal.get('gender', 'unknown')
    check, stages, gods = {}, {}, set()
    day_blade = pillars['day']['ganzhi'] in ('丙午', '戊午', '壬子')
    for slot, pillar in pillars.items():
        pos = POSITIONS[slot]
        name = stage(natal['day_master']['stem'], pillar['branch'])
        gid = f'G{STAGES.index(name) + 1:02d}'
        stages[slot] = gid + ' ' + name
        if slot == 'hour' and name == '衰':
            stages[slot] += '（时柱缺解）'
        if slot == 'hour' and name == '临官':
            stages[slot] += '（日禄归时）'
        # Day stem is the reference. Only the principal qi indexes a seat, never residual qi.
        main = pillar['hidden_stems'][0]['ten_god']
        visible = pillar['stem']['ten_god']
        gods.add(visible)
        gods.update(item['ten_god'] for item in pillar['hidden_stems'])
        for god in dict.fromkeys((visible, main)):
            if god not in SECTIONS:
                continue
            code, common, *topics = SECTIONS[god]
            check[code + '-0'] = common
            if slot == 'year' and god == '正财' and visible != god:
                continue  # This particular heading explicitly requires the year stem.
            check[code + '-' + pos] = topics['YMDH'.index(pos)]
        if slot == 'day':
            day_stage = gid
            if day_blade:
                stages[slot] += '（日刃）'
            if pillar['ganzhi'] in ('丙申', '戊申', '壬寅'):
                stages[slot] += '（阳干日坐病）'
            verse = f'D{DAY_HEADINGS.index(main) + 1:02d}'
            check[verse] = '日支本气' + main + '，口诀仅供对照'
    # An absence claim requires all four pillars, including secondary hidden stems.
    wealth = gods & {'正财', '偏财'}
    if not wealth and 'hour' in pillars:
        check['PC-0'] = '明藏未见财，勿据此断收入'
    if 'D10' in check and 'hour' in pillars and '偏印' in gods and '偏财' not in gods:
        check['D10'] += '，见偏印且无偏财，另查持续性'
    specific = {key: topic for key, topic in SPECIFIC.get(gender, {}).items()
                if key in check or key == day_stage}
    if gender == 'male':
        if '偏财' in wealth:
            specific['PC-0'] = '另核偏财是否旺，再看人际边界'
        elif not wealth and 'hour' in pillars:
            specific['PC-0'] = '关注伴侣照顾，不断定行为'
    if gender == 'female':
        if wealth:
            specific['PC-0'] = '须另核财旺再看经营偏好'
        if pillars['month']['stem']['ten_god'] == '七杀':
            specific['QS-M'] += '。月干透杀另有感情投入线索，不以喜忌为前提'
        if day_blade:
            specific['G05'] += '，日刃另看关系磨合'
    return {'source': 'Y1212', 'scope': gender, 'stages': stages, 'check': check, 'specific': specific}
