"""Bound the number of simultaneous GX/relations workers across all chat routes."""
from functools import lru_cache
import json
from threading import BoundedSemaphore

import dao_gx
import dao_yang
import lundao_pair
import reading_context

_CAPACITY = BoundedSemaphore(2)


@lru_cache(maxsize=32)
def _chart(pillars, gender, flows):
    # Cache only the anonymous mathematical input. Never keep account metadata,
    # questions, names or model replies, and never share mutable results.
    return json.dumps(dao_gx.gx_evidence(pillars, gender, flows), ensure_ascii=False)


def gx(pillars, gender, flows=None):
    with _CAPACITY:
        return json.loads(_chart(tuple(pillars), gender, tuple(flows) if flows else None))


def day_comparison(result):
    """Bind each label to the third pillar. Other cross-pillar interactions are separate."""
    stems = {label: row['pillars'][2][0] for label, row in zip(('甲方', '乙方'), result['people'])}
    parts = []
    for row in result['directions']:
        src, dst = row['source'], row['receiver']
        parts.append(f"以{dst}日主{stems[dst]}看{src}日干{stems[src]}，是{row['day_role']}")
    line = '。反过来，'.join(parts) + '。'
    missing = result.get('missing_hours')
    if missing and (samples := result.get('samples')):
        if result.get('zi_mode') == 'split-zi' and samples == 13 ** len(missing):
            line += f'{missing[0]}时辰不详。' if len(missing) == 1 else '两人时辰不详。'
            line += '固定三柱，十二时辰中子时分早晚，'
            line += '共' if len(missing) == 1 else '每人13种，两两搭配共'
        else:
            line += '时辰不详，本次共比较了'
        line += f'{samples}种时柱组合。仅供对照，不代表概率，也不能确定时辰。'
    return line


def _cross_half(charts):
    """Only distinct branches across known natal positions, outside the matching score."""
    sides = {}
    for who, pillars in charts.items():
        slots = {}
        for pos, pillar in zip('年月日时', pillars):
            slots.setdefault(pillar[1], []).append(pos)
        sides[who] = {b: who + '/'.join(ps) + '支' + b for b, ps in slots.items()}
    left, right = sides['甲方'], sides['乙方']
    notes = []
    for trio, element in zip(dao_yang._HARMONIES, '木火金水'):
        found = ''.join(b for b in trio if b in left or b in right)
        if len(found) != 2 or trio[1] not in found:
            continue
        links = [left[a] + '、' + right[b] for a, b in (found, found[::-1])
                 if a in left and b in right]
        if links:
            notes.append('及'.join(links) + f'，{found}半合候{element}（中神{trio[1]}，未判成化）')
    return notes


def pair(people, scene='general'):
    with _CAPACITY:
        result = lundao_pair.pair_evidence(people, scene)
    # Keep pillars indivisible and distinguish cross-chart roles from natal ones.
    charts = {person['id']: person['pillars'] for person in result['people']}
    result['cross_half'] = _cross_half(charts)
    gender = {'male': '男', 'female': '女', 'unknown': ''}
    labels = {p['id']: p['id'] + gender[p['gender']] + '日主' + p['pillars'][2][0]
              for p in result['people']}
    scope = '时点' if len(charts['甲方']) == 9 else '本命'
    result['limits'].append('source_pillars仅列来源方本命。明干、藏干按受方日主读，本方明干按来源方日主读。')
    for row in result['directions']:
        source = charts[row['source']]
        master = charts[row['receiver']][2][0]
        row['perspective'] = f"{scope} {labels[row['source']]}→{labels[row['receiver']]}"
        pillars = {}
        locations = {}
        for pos, pillar in zip('年月日时', source):
            atom = reading_context._pillar(pillar, master)
            locations.setdefault(pillar[0], []).append(pos + '干')
            for hidden in atom['hidden_stems']:
                locations.setdefault(hidden['stem'], []).append(pos + '支藏')
            own_role = '日主' if pos == '日' else reading_context._stem(pillar[0], source[2][0])['ten_god']
            pillars[pos + '柱' + pillar] = {
                '明干': pillar[0] + atom['stem']['ten_god'],
                '本方明干': pillar[0] + own_role,
                '藏干': [h['stem'] + h['ten_god'] for h in atom['hidden_stems']]}
            if pos == '日' and atom['stem']['ten_god'] != row['day_role']:
                raise RuntimeError('日干双向核对未通过')
        row['source_pillars'] = pillars
        if 'channels' in row:
            signals = row['receiver_signals'] = row.pop('channels')
            for signal in signals:
                signal['来源本命同字'] = locations.get(signal['stem'], '明藏均无')
    if not result['missing_hours']:
        result['limits'].append('receiver_signals为受方收到的信号，可能经转向或回传。stem只标分解维度，'
                                '即使来源本命有同字，也不能把贡献归给该字。流层另查各盘外来流层。')
    return result
