"""本命主题与古籍双人条件。两者均不参与评分。"""
from fractions import Fraction

from .bridge import gx, rc, y1212_match


# 仅选公开的普通分支。依赖岁运的「合伙」不在本命范围内。
_COMMON = set('同辈 热心 同争 手足 互助 争执 争论 分财 争财 表达 直言 守则'.split())
_TOPICS = {
    'general': _COMMON,
    'team': _COMMON | set('机会 社交 职责 官喜 官忌 日责 自立 持续 半途 合会'.split()),
    'partners': _COMMON | set((
        '年财男 日助 日压 合会 外合 他合 晚侣 男偏 无财男 日偏 日偏男 日偏女 '
        '侣象 早缘 纠缠 月透 决断 杀压 时缘 官侣喜 官侣忌 日食 妻财 财男 财女 '
        '偏婚 偏男 官男 官女 伤情 伤刃 刚强 家责 印男 枭男 枭女'
    ).split()),
}


def personal(pillars, gender, scene):
    """保留结构命中、模型共识、分歧和缺项。相同条件合并出处。"""
    natal = y1212_match.match(pillars[:4], gender)
    topics = _TOPICS[scene]
    rows = {}
    for row in natal['rows']:
        key = row['key']
        if key not in topics or row['status'] not in ('T', 'H', 'V', 'U'):
            continue
        name = y1212_match.SAME.get(key, key)
        if name not in rows:
            rows[name] = dict(key=name, refs=[], topic=row['topic'], condition=row['condition'],
                              status=row['status'], modes=row['modes'], missing=row['missing'])
        rows[name]['refs'].append(row['ref'])
    return dict(source='Y1212', gender=gender, seat=natal['seat'], day_ref=natal['day_ref'],
                stages=natal['stages'], rows=list(rows.values()))


def _share(pillars, gods):
    """只统计本命明藏的合化后留存量，保留日支，去掉日主本人。"""
    _, slots = gx.validate_and_normalize_pillars(pillars[:4])
    trace = {}
    gx._evaluate_normalized(slots, (), trace=trace)
    selected = {i for i, stem in enumerate(gx.STEMS)
                if rc._stem(stem, pillars[2][0])['ten_god'] in gods}
    part = total = 0
    for slot, layer, idx, mass in trace['retained']:
        if slot == 2 and layer == 'S':
            continue
        total += mass
        if idx in selected:
            part += mass
    return part / total if total else None


def _narrow_example(male, female):
    """《太黅》卷六的较窄例子。分别列字面同现和把「犯」试读为忌的结果。"""
    readings = {}
    for person, god in ((male, '劫财'), (female, '伤官')):
        p = tuple(person['pillars'][:4])
        labels = y1212_match._natal(p)[1]['labels']
        readings[god] = {mode: table.get(god, '缺席') for mode, table in labels.items()}
    trials = {}
    for mode in ('五项复核', 'K5'):
        values = [row[mode] for row in readings.values()]
        trials[mode] = (False if '缺席' in values or '喜' in values else
                        True if values == ['忌', '忌'] else None)
    return dict(source='太黅·卷六·男女合婚', roles=readings,
                both_present=all('缺席' not in v.values() for v in readings.values()),
                adverse_hypothesis=trials)


def marriage(left, right, scene):
    """R03 的双向叙述只评一次。两个「重」的阈值均为工程假设。"""
    result = dict(source='R03 神峰通考·男女合婚说')
    if scene != 'partners':
        return dict(result, status='not_applicable', reason='scene')
    people = {person['gender']: person for person in (left, right)}
    if 'unknown' in people:
        return dict(result, status='unknown', reason='gender')
    if len(people) != 2:
        return dict(result, status='not_applicable', reason='gender')
    male, female = people['male'], people['female']
    if len(male['pillars']) < 4 or len(female['pillars']) < 4:
        return dict(result, status='unknown', reason='hour')
    peers = _share(male['pillars'], ('比肩', '劫财'))
    output = _share(female['pillars'], ('食神', '伤官'))
    if peers is None or output is None:
        return dict(result, status='unknown', reason='retained')
    checks = {str(t): peers >= t and output >= t for t in (Fraction(1, 3), Fraction(2, 5))}
    status = 'hit' if all(checks.values()) else 'split' if any(checks.values()) else 'miss'
    return dict(result, status=status, hypotheses=checks, narrow=_narrow_example(male, female),
                male=dict(id=male['id'], group='比劫', share=float(peers)),
                female=dict(id=female['id'], group='食伤', share=float(output)))
