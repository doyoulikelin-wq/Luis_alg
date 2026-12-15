"""论道单盘证据。GX 及 Y1212 自带顶层导入，限在独立解释器内运行。"""
import json
import os
from pathlib import Path
import subprocess
import sys


def gx_evidence(pillars: list[str], gender: str, flows=None) -> dict:
    """年、月、日、时。流层顺序为大运、年、月、日、时，缺项用 None。"""
    if gender not in ('male', 'female', 'unknown'):
        raise ValueError('性别须为 male、female 或 unknown')
    if not isinstance(pillars, (list, tuple)) or len(pillars) not in (3, 4):
        raise ValueError('请提供三柱或四柱')
    if flows is not None and (not isinstance(flows, (list, tuple)) or len(flows) != 5):
        raise ValueError('流层须按大运、流年、流月、流日、流时提供五个位置')
    if len(pillars) == 4 and pillars[3] is None:
        pillars = pillars[:3]
    values = [*pillars, *(x for x in flows or () if x is not None)]
    if any(not isinstance(x, str) or len(x) != 2 for x in values):
        raise ValueError('每柱应包含一个天干和一个地支')
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(Path(__file__).resolve())],
            input=json.dumps([pillars, gender, flows]), capture_output=True, encoding='utf-8',
            timeout=20, check=True,
            env={'GUIGUI_ALG_ROOT': os.environ.get('GUIGUI_ALG_ROOT', '')},
        )
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise RuntimeError('单盘算核不可用，请核对算法部署与运行时间') from exc
    if 'error' in data:
        raise ValueError(data['error'])
    return data


def _seat(m, p):
    """复用 12/15 七点复验。固定合化后其余量，单独改变日支本气。"""
    import y1212_seat

    gx = m.gx
    _, slots = gx.validate_and_normalize_pillars(p)
    trace = {}
    base = gx._evaluate_normalized(slots, (), trace=trace)
    stem = m.rc.hidden_stems(p[2][1])[0]
    i = gx.STEMS.index(stem)
    # 同干中排除日元本身，保留其他位置和实际出现的流层。
    same = {(j, layer): v for j, layer, k, v in trace['retained']
            if k == i and (j, layer) != (2, 'S')}
    q = same[2, 'B']
    other = sum(same.values()) - q

    def score(change, removed=()):
        u = list(base['u'])
        u[i] += change
        for index in removed:
            u[index] = 0
        return gx._score_network(u, p[2][0], p[1][1], p[6][1] if len(p) == 9 else None)

    def check(a, b):
        delta = a['J'] - b['J']
        parts = [x-y for x, y in zip(a['utilities'], b['utilities'])]
        bound = m.comparison._radius((delta, *parts))
        sign = y1212_seat._classify([(delta, bound)])
        return '疑' if sign == '未定' else sign, delta, bound, parts

    levels = (1, 2, 4, 8, 12, 14, 15)
    trials = [check(base, score(-q*n/16)) for n in levels]
    signs = ''.join(test[0] for test in trials)
    without = score(-q)
    whole = check(base, without)[0]
    alternate = check(score(-other), score(-q-other))[0]
    result = {
        '日支本气': stem,
        '原七点': ''.join('正' if d > 0 else '负' if d < 0 else '平' for _, d, _, _ in trials),
        '变权七点': signs, '在场判': whole, '撤下判': alternate,
        '局部保留方向': signs[0] if len(set(signs)) == 1 and signs[0] == whole else '疑',
        '加半判': check(score(q/2), base)[0],
        '明增判': check(gx._evaluate_normalized(slots, (2*i,)), base)[0],
        '藏增判': check(gx._evaluate_normalized(slots, (2*i+1,)), base)[0],
        '同干撤下翻向': {whole, alternate} == {'正', '负'},
    }
    # 标明哪个权重转移会令保留方向不稳，保留原权重的符号供复核。
    if '疑' in signs:
        edge = min(range(len(trials)), key=lambda j: abs(trials[j][1])/trials[j][2]
                   if trials[j][2] else float('inf'))
        _, delta, radius, parts = trials[edge]
        if radius:
            labels = ('首用', '辅用', '寒暖', '结构', '承载')
            a, b = parts.index(max(parts)), parts.index(min(parts))
            if delta < 0:
                a, b = b, a
            result.update(最敏感减量=f'{levels[edge]}/16', 变权方向=labels[a]+'→'+labels[b])
    gods = [m.rc._stem(s, p[2][0])['ten_god'] for s in gx.STEMS]
    if gods[i] in ('正财', '比肩'):
        # 位置效应不能代替整组作用。单独比较正财对印与全财对印。
        target = m.y.INK if gods[i] == '正财' else m.y.MONEY
        def effect(reduced):
            return m.y.number(sum(base['h'][gods.index(g)] - reduced['h'][gods.index(g)] for g in target))
        result.update(日支影响目标='印' if gods[i] == '正财' else '财', 日支对目标量=effect(without))
        if gods[i] == '正财':
            result.update(全财对印量=effect(score(0, [i, gods.index('偏财')])),
                          偏财对印量=effect(score(0, [gods.index('偏财')])))
    return result


def _rank(m, p):
    import y1212_curve

    result = m.gx.rank_all_32(p, k=5)
    choices = [r['tag'] for r in result['directions']
               if r['rank'] == 1 and r['pure'] and r['elements']]
    stem = m.rc.hidden_stems(p[2][1])[0]
    response = y1212_curve.Response(p)
    axis = response.curve(stem)
    return {
        'rule_id': result['rule_id'],
        '首选组合': choices,
        '动作Top5': [f"{r['rank']}.{r['name']}" for r in result['actions']],
        '组合Top5': [f"{r['rank']}.{r['tag']}" for r in result['directions']],
        '日支复核': _seat(m, p),
        '本命同干曲线': {'干': stem, '峰位': axis['edge'],
                         '固定量与重算相反': [r['action'] for r in response.action_check(stem) if r['opposite']]},
    }


def _topics(m, chart):
    # 只取匹配器合并后仍有效的普通条目。存疑或禁断条目不送给模型。
    selected = {'结构议题': {}, '四读候选': {}, '分歧待核': []}
    ordinary = {row['key']: row for row in chart['rows'] if m.y.RULES[row['key']][1] == '普通'}
    for key, row in ordinary.items():
        if row['status'] == 'V':
            selected['分歧待核'].append(row['ref'] + '/' + key)
    for key, refs in chart['groups'].items():
        if key not in ordinary:
            continue
        row = ordinary[key]
        ref = '+'.join(refs) + '/' + key
        category = '结构议题' if row['status'] == 'T' else '四读候选'
        topic = row['topic']
        if key == '财女':
            topic = '伴侣关怀须另核财喜忌及现实互动'
        selected[category][ref] = topic
    return selected


def _stages(chart):
    return [r['slot'] + r['name'] + '/' + r['ref'] + ''.join('·' + t for t in r['tags']
            if t not in ('male', 'female')) for r in chart['stages'] if r['available']]


def _evidence(root, m, p, gender, flows):
    from universal_backend import VERSION
    import y1212_seat

    full = len(p) == 4 and flows is not None and all(flows[1:])
    if any(x is not None and not m.rc.valid_pillar(x) for x in flows or ()):
        return {'error': '流层干支不合法'}
    try:
        m.y.facts_for(p + flows if full else p)
    except ValueError as exc:
        return {'error': str(exc)}
    chart = m.match(p, gender)
    cell = p[2][0] + p[1][1]
    index = json.loads((root/'gx/rules/universal_source_locations.json').read_bytes())
    source = index['cells'][cell]
    yang = {
        '日坐': chart['day_ref'] + '/' + chart['seat'],
        '十二宫': _stages(chart),
        '分支计数': chart['counts'], **_topics(m, chart),
    }
    out = {
        'version': VERSION + '/Y1212-1215', 'pillars': p, 'gender': gender,
        'source': {'表6.1': cell, '工程尊佐': source['pair'], '书': index['title'],
                   '章': source['section'], '行': source['source_line'],
                   '段号': source['passage_id'], '与原文关系': source['relationship']},
        'natal': None, 'flow': None, 'yang': yang,
        'scope': ['段号用于定位，只有 explicit_pair 明列尊佐。Y1212 仅供讨论，结构议题不判吉凶，四读候选需核实。'],
    }
    scope = out['scope']
    if gender == 'unknown':
        scope.append('性别未知，跳过男女专属判断。')
    if not chart['model']:
        scope.append('缺时柱，只核可见结构，不定强弱、喜忌或流层。')
        return out
    model = chart['model']
    out['natal'] = _rank(m, p)
    if chart['seat'] in ('比肩', '正财'):
        local = out['natal']['日支复核']
        review = y1212_seat.review(p, gender)
        # K5 不覆盖位置效用。三点对照须经两端留出和七点变权复验。
        if local['局部保留方向'] != '疑' and not local['同干撤下翻向']:
            local['日坐补充候选'] = [m.y.RULES[k][0] + '/' + k for k in review['trial']]
    yang.update({'本命强弱': model['strength'], '本命十神': model['labels'],
                 '本命制化量差': model['impact'],
                 '本命制化候选': {r['name']: r['decision'] for r in model['paths'] if r['exists']}})
    scope.extend([
        'GX 各算32个动作、32个组合，按名次展示。只取首选组合，空即无增补。十神两法不一、待核或制化为 null 时不定性。',
        '制化、日支影响量为在场减撤去后的目标量差，效用和量差均无量纲。日支对印的影响须与全财分读。',
        '七点为减日支本气1、2、4、8、12、14、15个十六分之一的保留效用方向。转移1/40权重可变号记疑。撤下判仅移除别处同干后复验。日坐先看局部保留，正负不指现实吉凶。增量、保留和固定量曲线分读，分歧不作定论。',
    ])
    if full:
        state = p + flows
        current = m.match(state, gender)
        top = _topics(m, current)
        top['十二宫'] = _stages(current)
        changes = {k: v for k, v in top.items() if v != yang[k]}
        out['flow'] = {'流层': flows, **_rank(m, state),
                       '相对本命效用差': current['flow']['delta'],
                       '比肩贡献': current['flow']['peer'], '替换议题栏': changes,
                       '时点制化量差': current['flow']['impact']}
        scope.append('流层只看给定时点，未给大运不补。替换只对该时点生效。')
    elif flows is not None and any(flows):
        scope.append('流年、月、日、时未齐，未做时点联合试算。')
    return out


def _root():
    if os.environ.get('GUIGUI_ALG_ROOT'):
        return Path(os.environ['GUIGUI_ALG_ROOT'])
    here = Path(__file__).resolve().parent
    for path in (here.parent, here/'alg', here.parent.parent/'work/Luis_alg'):
        if (path/'gx/y1212_match.py').is_file():
            return path
    raise FileNotFoundError('GUIGUI_ALG_ROOT')


if __name__ == '__main__':
    root = _root()
    sys.path.insert(0, str(root/'gx'))
    import y1212_match
    print(json.dumps(_evidence(root, y1212_match, *json.load(sys.stdin)), allow_nan=False))
