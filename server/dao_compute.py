"""Bound the number of simultaneous GX/relations workers across all chat routes."""
from functools import lru_cache
import json
from threading import BoundedSemaphore

import dao_gx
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
    if result.get('samples'):
        line += f"时柱未齐，另按{result['samples']}种时柱组合看变化。"
    return line


def pair(people, scene='general'):
    with _CAPACITY:
        result = lundao_pair.pair_evidence(people, scene)
    # Keep pillars indivisible and distinguish cross-chart roles from natal ones.
    charts = {person['id']: person['pillars'] for person in result['people']}
    for row in result['directions']:
        master = charts[row['receiver']][2][0]
        pillars = {}
        for pos, pillar in zip('年月日时', charts[row['source']]):
            atom = reading_context._pillar(pillar, master)
            pillars[pos + '柱' + pillar] = {
                '明干': pillar[0] + atom['stem']['ten_god'],
                '藏干': [h['stem'] + h['ten_god'] for h in atom['hidden_stems']]}
            if pos == '日' and atom['stem']['ten_god'] != row['day_role']:
                raise RuntimeError('日干双向核对未通过')
        row['source_pillars'] = pillars
    return result
