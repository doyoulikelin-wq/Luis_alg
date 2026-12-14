"""Offline request boundary. All numeric scenarios operate on GX-compatible charts."""
from itertools import combinations
from math import fsum

from .bridge import calendar, gx
from .charts import Chart, ZERO
from .dynamics import Network, Structure, distance, weights
from .experiments import group, hour_range, pair
from .tradition import marriage, personal

MODEL = 'GX-Peer-1.0'


def _check_zi(p, zi):
    if zi == 'zi23':
        for k in (2, 7):
            if k+1 < len(p) and p[k+1] and p[k+1][1] == '子':
                if p[k+1][0] != gx.STEMS[2*(gx.STEMS.index(p[k][0]) % 5)]:
                    raise ValueError('zi23 的子时须按所填日干起时，请核对换日方式')


def _person(item, zi):
    if isinstance(item, dict) and 'birth' in item:
        calendar.fields(item, ('id', 'birth'))
        natal, _, _, _ = calendar.inputs(dict(schema=calendar.SCHEMA, birth=item['birth'], zi_mode=zi))
        return dict(id=item['id'], pillars=tuple(natal), gender=item['birth']['gender'], birth=item['birth'])
    calendar.fields(item, ('id', 'pillars'), ('gender',))
    p = item['pillars']
    if not isinstance(p, (tuple, list)):
        raise ValueError('pillars 需要三柱、四柱或九槽数组')
    if len(p) == 3:
        if not all(isinstance(s, str) and s in gx.JIAZI_60 for s in p):
            raise ValueError('三柱中有非法干支')
        # Validate the year/month without assigning a birth hour.
        gx._check_ym_dh_pair(p[0], p[1], '甲子', '甲子', '本命')
    elif gx.validate_and_normalize_pillars(p)[0] == 0:
        p = p[:4]
    _check_zi(p, zi)
    gender = item.get('gender', 'unknown')
    if gender not in ('male', 'female', 'unknown'):
        raise ValueError('gender 只接受 male、female、unknown')
    return dict(id=item['id'], pillars=tuple(p), gender=gender)


def _contacts(raw, people):
    if not isinstance(raw, list):
        raise ValueError('contacts 需要有向接触列表')
    seen = set()
    for edge in raw:
        if not isinstance(edge, (list, tuple)) or len(edge) != 3:
            raise ValueError('接触格式为 [来源, 接收者, 强度]')
        j, i, w = edge
        if not all(isinstance(k, str) and k in people for k in (j, i)) or j == i:
            raise ValueError('接触必须连接两个不同的已知成员')
        if (j, i) in seen:
            raise ValueError('同一方向的接触不能重复')
        seen.add((j, i))
        if type(w) not in (int, float) or not 0 <= w <= 1:
            raise ValueError('接触强度须在 0 至 1 之间')
    return raw


def _frames(request, people, contacts, zi):
    frames = request.get('timeline', [])
    if not isinstance(frames, list):
        raise ValueError('timeline 需要按时间排列的数组')
    previous_at = None
    for k, f in enumerate(frames):
        calendar.fields(f, ('rounds',), ('label', 'contacts', 'layers', 'observation'))
        if type(f['rounds']) is not int or f['rounds'] < 1:
            raise ValueError('rounds 须为正整数')
        if 'label' in f and not isinstance(f['label'], str):
            raise ValueError('label 须为文字')
        if 'layers' in f and 'observation' in f:
            raise ValueError('同一步只能使用一种流盘来源')
        pillars = {i: p['pillars'] for i, p in people.items()}
        if 'layers' in f:
            layers = f['layers']
            if not isinstance(layers, dict) or layers.keys() != people.keys():
                raise ValueError('layers 需要为每一位成员提供大运及流年、月、日、时')
            for i, extra in layers.items():
                if not isinstance(extra, list) or len(extra) != 5 or any(x is None for x in extra[1:]):
                    raise ValueError('五个流层中只有未起运的大运可为空')
                pillars[i] = pillars[i][:4] + tuple(extra)
                gx.validate_and_normalize_pillars(pillars[i])
                _check_zi(pillars[i], zi)
        if 'observation' in f:
            point = calendar.fields(f['observation'], ('at',), ('longitude', 'meridian'))
            at = calendar.instant(point['at'])
            if previous_at is not None and at <= previous_at:
                raise ValueError('观察时刻必须递增')
            previous_at = at
            for i, person in people.items():
                if 'birth' not in person:
                    raise ValueError('使用 observation 必须提供每人的 birth，手填四柱请使用 layers')
                _, obs, _, _ = calendar.inputs(dict(schema=calendar.SCHEMA, birth=person['birth'],
                                                     zi_mode=zi, observations=[point]))
                pillars[i] = tuple(obs[0][1])
        active = _contacts(f['contacts'], people) if 'contacts' in f else contacts
        label = f.get('label', f.get('observation', {}).get('at', str(k+1)))
        yield label, f['rounds'], active, pillars


def _replay(frames, initial, ratio):
    """State is carried between frames, measured relative to each new frame's local mass."""
    x = dict.fromkeys(initial.charts, ZERO)
    timeline = []
    structure = initial
    for label, rounds, contacts, pillars in frames:
        if any(structure.charts[i].pillars != p for i, p in pillars.items()):
            structure = Structure({i: Chart(i, p) for i, p in pillars.items()})
        net = Network(structure, weights(pillars, contacts))
        eq, check = net.equilibrium(ratio)
        start = x
        path = []
        for turn in range(1, rounds+1):
            x = net.step(x, ratio)
            path.append(dict(turn=turn, fit={i: c.fit(x[i]) for i, c in structure.charts.items()},
                             mass={i: fsum(v) for i, v in x.items()}))
        timeline.append(dict(label=label, pillars=pillars, weights=net.rows, start=start, path=path,
                             end=x, triples=net.triples, convergence=check, distance=distance(x, eq),
                             equilibrium={i: c.fit(eq[i]) for i, c in structure.charts.items()}))
    return timeline


def analyze(request):
    """Return the isolated dyads, conditional group and optional contact history."""
    calendar.fields(request, ('people',), ('scene', 'budget', 'contacts', 'timeline', 'zi_mode'))
    raw = request['people']
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValueError('至少需要两位成员')
    budget = request.get('budget', 0.10)
    if type(budget) not in (int, float) or not 0 <= budget <= 0.25:
        raise ValueError('budget 须在 0 至 0.25 之间')
    scene = request.get('scene', 'general')
    if scene not in ('general', 'partners', 'team'):
        raise ValueError('scene 只接受 general、partners、team')
    zi = request.get('zi_mode', 'split-zi')
    if zi not in ('split-zi', 'zi23'):
        raise ValueError('zi_mode 只接受 split-zi、zi23')
    people = {}
    for item in raw:
        p = _person(item, zi)
        i = p['id']
        if not isinstance(i, str) or not i.strip() or i != i.strip() or i in people:
            raise ValueError('成员 id 必须是不同的非空字符串，首尾不留空格')
        people[i] = p
    people = dict(sorted(people.items()))
    contacts = _contacts(request['contacts'], people) if 'contacts' in request else None
    if len({len(p['pillars']) == 9 for p in people.values()}) != 1:
        raise ValueError('同一快照不能混用本命与九槽流盘')
    ratio = budget/(1-budget)
    missing = [i for i, p in people.items() if len(p['pillars']) == 3]
    if missing and request.get('timeline', []) != []:
        raise ValueError('缺时无法保持同一组动态状态，请先移除 timeline 查看逐对时柱范围')
    frames = list(_frames(request, people, contacts, zi))
    charts = {i: Chart(i, p['pillars']) for i, p in people.items() if i not in missing}
    structure = Structure(charts)
    profiles = {}
    for i, p in people.items():
        profile = charts[i].profile() if i in charts else dict(id=i, pillars=list(p['pillars']))
        profiles[i] = dict(**profile, tradition=personal(p['pillars'], p['gender'], scene))
    pairs = []
    for i, j in combinations(people, 2):
        left, right = people[i], people[j]
        if i in missing or j in missing:
            result = hour_range(left, right, ratio, zi)
        else:
            result = dict(status='complete', **pair(structure, (i, j), budget))
        result['marriage'] = marriage(left, right, scene)
        pairs.append(result)

    def key(r):
        return tuple(round(r['summary'][k], 10) for k in ('min_fit', 'mean_fit'))

    ranked = sorted((r for r in pairs if 'summary' in r), key=key, reverse=True)
    for n, r in enumerate(ranked):
        r['rank'] = n+1 if not n or key(r) != key(ranked[n-1]) else ranked[n-1]['rank']
    answer = dict(model=MODEL, scene=scene, budget=budget, zi_mode=zi, stems=gx.STEMS,
                  profiles=profiles, pairs=pairs, missing_hours=missing,
                  scope='offline_model_only')
    if missing:
        return dict(answer, status='pending_hour', group=None, timeline=None)
    return dict(answer, status='complete', group=group(structure, contacts, ratio),
                timeline=_replay(frames, structure, ratio))
