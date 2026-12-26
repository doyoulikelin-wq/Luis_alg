"""论道双人模式。研究算核单独安装，避免与常规问答的同名模块互相覆盖。"""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

MODEL = 'GX-Relations-3.0-lab'
KERNEL = 'GX-Peer-1.0'
_IDS = ('甲方', '乙方')


def _request(people, scene):
    if not isinstance(people, (list, tuple)) or len(people) != 2:
        raise ValueError('双人论道需要两个人的命盘')
    if scene not in ('general', 'team', 'partners'):
        raise ValueError('请选择通用、协作或伴侣场景')
    rows = []
    for side, person in zip(_IDS, people):
        if not isinstance(person, dict):
            raise ValueError(f'{side}资料格式有误')
        if 'birth' in person or person.get('profile') is True:
            raise ValueError(f'{side}请先选定一种排盘方式，只传排好的干支')
        p = person.get('pillars')
        if not isinstance(p, (tuple, list)) or len(p) not in (3, 4, 9):
            raise ValueError(f'{side}需提供三柱、四柱或九槽')
        p = list(p)
        if len(p) == 4 and p[3] in ('', None):
            p.pop()
        if len(p) == 9 and p[4] == '':
            p[4] = None
        if any(not (isinstance(z, str) and len(z) == 2)
               for n, z in enumerate(p) if not (n == 4 and z is None)):
            raise ValueError(f'{side}干支格式有误，九槽仅大运可空')
        gender = person.get('gender', 'unknown')
        if gender not in ('male', 'female', 'unknown'):
            raise ValueError(f'{side}性别标记有误')
        rows.append(dict(id=side, gender=gender, pillars=p))
    # Luck cycles are personal. The four observation pillars share one clock.
    if rows[0]['pillars'][5:] != rows[1]['pillars'][5:]:
        raise ValueError('两人须使用同一时点的流年、流月、流日、流时，或同时只看本命')
    return dict(scene=scene, people=rows, zi_mode='split-zi')


def pair_evidence(people, scene='general'):
    """按输入次序绑定甲方与乙方。只将干支与性别送入子进程，不传账号、姓名和对话。"""
    request = _request(people, scene)
    root = Path(os.getenv('GUIGUI_RELATIONS_ROOT', '/opt/example-app/relations')).resolve()
    if not (root / 'matching/study.py').is_file():
        raise RuntimeError('双人匹配算核尚未安装')
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()), str(root)],
            input=json.dumps(request).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={}, timeout=15, check=True)
        answer = json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('双人匹配计算超时') from exc
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError('双人匹配算核运行失败，请检查版本与依赖') from exc
    if not isinstance(answer, dict):
        raise RuntimeError('双人匹配结果不完整')
    if 'error' in answer:
        raise ValueError(answer['error'])
    # Do not bind names to a partial or reordered response.
    directions = answer.get('directions')
    if (answer.get('people') != request['people'] or not isinstance(directions, list)
            or len(directions) != 2
            or any(not isinstance(d, dict) or not d.get('day_role')
                   or (d.get('source'), d.get('receiver')) != expected
                   for d, expected in zip(directions, (_IDS, _IDS[::-1])))):
        raise RuntimeError('双人匹配结果与双方资料不符')
    for row, original in zip(answer['people'], people):
        row['name'] = original.get('name') or row['id']
    return answer


def _known_relations(rows):
    """缺时只列原局已知干支之间的关系。零质量占位只用于查表，不参加数值计算。"""
    from matching.charts import Atom
    from matching.interactions import pair_edges

    def chart(row):
        def atoms(layer, index):
            return [Atom(row['id'], i, layer, p[index], (), 0.)
                    for i, p in enumerate(row['pillars'][:4])]
        return SimpleNamespace(stems=atoms('S', 0), branches=atoms('B', 1))

    return [edge.record() for edge in pair_edges(*(chart(r) for r in rows))]


def _edges(edges):
    # 查表关系只取决于干支。合并同一方重复的字，保留全部落点和并存关系。
    grouped = {}
    for edge in edges:
        candidate = '（候选' + edge['candidate'] + '）' if edge['candidate'] else ''
        key = (edge['name'] + candidate, tuple(sorted((who, pos[1], char)
                                                      for who, pos, char in edge['at'])))
        slots = grouped.setdefault(key, {})
        for who, pos, char in edge['at']:
            slots.setdefault((who, pos[1], char), set()).add(pos[0])
    lines = []
    for (relation, atoms), slots in grouped.items():
        positions = []
        for who, layer, char in atoms:
            seen = slots[who, layer, char]
            positions.append(who + '/'.join(p for p in '年月日时' if p in seen) + layer + char)
        lines.append('、'.join(positions) + relation)
    return lines


def _direction(d):
    envelope = d['envelope']['fit']
    roles = d['ten_roles']
    strongest = sorted(roles['channels'], key=lambda r: -abs(r['contribution']))[:2]
    seat = d['seat_trace']
    supply = d['supply']
    plans = [{'need': ''.join(plan['elements']), 'one_route': next(iter(plan['routes']), None)}
             for plan in supply['plans']]
    result = dict(source=d['source'], receiver=d['receiver'], day_role=d['day_role'],
                  delta=d['delta'], rotation=d['comparisons']['rotation']['value'], fit=d['fit'],
                  label=d['label'], sensitivity=[envelope[k] for k in ('low', 'high')],
                  relay_flip=d['origins']['relay_flip'],
                  mechanisms=d['mechanisms']['parts'], by_pillar=d['by_pillar'],
                  supply=dict(status=supply['status'], plans=plans),
                  seat={k: seat[k] for k in ('day_ref', 'seat', 'other_day_same')},
                  channels=[{k: c[k] for k in ('stem', 'role', 'contribution', 'natal', 'turns')}
                            for c in strongest if c['mass']],
                  prompt=roles['prompt'])
    if d['specificity']:
        result['specificity'] = [s['interaction'] for s in d['specificity']]
    if 'reading' in d:
        reading = d['reading']
        result['reading'] = dict(candidate=reading['direction'],
                                 **{k: v['direction'] for k, v in reading['controls'].items()})
    return result


def _tradition(pair):
    m = pair['marriage']
    if 'narrow' not in m:
        return dict(status=m['status'], reason=m['reason'])
    texts = pair['texts']
    return dict(source=m['source'], status=m['status'], hypotheses=m['hypotheses'],
                note='男比劫重和女食伤重的两种假设界线只作原局文本对读。命取年支或日支有分歧时并列。',
                narrow=m['narrow'],
                sanming=[{k: t[k] for k in ('ref', 'receiver', 'disagreement')}
                         for t in texts['sanming']],
                yuan=[{k: t[k] for k in ('ref', 'receiver', 'status', 'need', 'strong_supply_proxy')}
                      for t in texts['yuan'] if t['status'] != 'outside'])


def _compute(req, root):
    sys.path.insert(0, str(root))
    from matching.charts import god
    from matching.study import study, load_reading

    weights = root / 'reading.json'
    reading = load_reading(weights) if weights.is_file() else None
    try:
        data = study(req, reading=reading)
    except ValueError as exc:
        return dict(error=str(exc))
    if (data['model'], data['kernel']) != (MODEL, KERNEL):
        raise RuntimeError('算核版本有误')
    out = {k: data[k] for k in ('model', 'kernel', 'scene', 'status', 'budget', 'zi_mode', 'missing_hours')}
    rows = out['people'] = req['people']
    pair = data['pairs'][0]
    limits = ['双人等量接触假设。source作用于receiver，day_role按受方看来源方日干。'
              'relations只列跨盘本命关系，/并列同字柱位，relation_count为合并前条数。'
              '合冲可并存，次序、条数不定强弱或持续性。跨盘合只记候选，不借对方透干判本局成化。']
    if data['missing_hours']:
        out['samples'] = len(pair['samples'])
        out['directions'] = [dict(source=a['id'], receiver=b['id'],
                                  day_role=god(a['pillars'][2][0], b['pillars'][2][0]),
                                  fit_range=pair['ranges'][b['id']])
                             for a, b in (rows, rows[::-1])]
        edges = _known_relations(rows)
        limits.append('只列已知柱。固定所给三柱，早晚子时分列，每位缺时者枚举13种时柱，不取平均，不赋概率。'
                      'fit_range为各受方单独的范围，端点可能来自不同组合。比较双方必须用同一组时柱，'
                      '不能拼接各自最优值。此处未按生日重排，不覆盖日期未知、交节或民用23点换日的全部情况。')
    else:
        out['directions'] = [_direction(d) for d in pair['directions']]
        edges = pair['relations']
        limits.append('delta为接触减受方独处，rotation为接触减等量五行轮换均值，fit取两差较小值。'
                      '均为无量纲模型差，正值不推实际获益或成功概率。sensitivity为接触预算和权重变动下的界。'
                      'by_pillar分解来源四柱贡献；十神信号按受方分解，仅列贡献绝对值前两项，'
                      'natal为受方原局喜忌两法。supply看来源方有根明干同类或相生补足受方所需，每项只列一条路径。')
        if len(rows[0]['pillars']) == 9:
            limits.append('双人流盘快照，空大运未补算。跨盘冲合按本命，不用本命样本校正流盘。')
        else:
            limits.append('specificity为扣除双方各自平均效应后的两组模拟参照差。')
        if 'reading' in out['directions'][0]:
            limits.append('reading为文字对照模型及两项基线的方向，比较delta正负，非真人结果。')
    if req['scene'] == 'partners':
        out['tradition'] = _tradition(pair)
    out.update(relations=_edges(edges), relation_count=len(edges), limits=limits)
    return out


def _compact(obj):
    if isinstance(obj, dict):
        return {k: _compact(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_compact(v) for v in obj]
    if isinstance(obj, float):
        return float(format(obj, '.7g'))
    return obj


if __name__ == '__main__':
    print(json.dumps(_compact(_compute(json.load(sys.stdin), Path(sys.argv[1]))), allow_nan=False))
