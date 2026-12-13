"""Offline Y1212 matcher. Public rule metadata only, no private interpretations."""
import argparse
import json
from collections import Counter
from functools import lru_cache

import y1212 as y
import y1212_compare as comparison
from y1212 import gx, notes, rc

MODES = ('五项严读', '五项宽读', 'K5严读', 'K5宽读')
STATUS = {'T': '结构成立', 'H': '四种试算均成立', 'V': '部分试算成立',
          'U': '前提未定', 'F': '条件排除', 'B': '不作断语', 'L': '原句存疑'}
# These pairs refer to the same tendency. Keep both source locators, one answer.
SAME = {'财男': '日助', '争论': '争执'}


def _presence(flags):
    if any(flags):
        return True
    return None if None in flags else False


def _contribution(base, trace, group, flow_month=None):
    """Same fixed conversion removal as H3. Never remove the day stem itself."""
    u = list(base['u'])
    day = gx.STEMS.index(base['day_stem'])
    for i in group:
        u[i] = trace['day_retained'] if i == day else 0
    without = gx._score_network(u, base['day_stem'], base['natal_month'], flow_month)
    return base['J'] - without['J'], base['h'][day] - without['h'][day]


def _mechanisms(base, trace, flow_month=None):
    """Remove one channel at a time, measuring changes in its proposed targets."""
    gods = [rc._stem(s, base['day_stem'])['ten_god'] for s in gx.STEMS]
    def impact(src, dst):
        u = list(base['u'])
        for g in src:
            i = gods.index(g)
            u[i] = trace['day_retained'] if g == '比肩' else 0
        off = gx._score_network(u, base['day_stem'], base['natal_month'], flow_month)
        return {g:y.number(base['h'][gods.index(g)] - off['h'][gods.index(g)]) for g in dst}
    return {'食神': impact(['食神'], ['正财', '偏财', '正官', '七杀']),
            '比劫': impact(y.PEERS, ['正财'])}


def _positions(p, info):
    """Facts for editorial questions. These do not promote a disputed verse."""
    dm = p[2][0]
    money = next(s for s in gx.STEMS if rc._stem(s,dm)['ten_god'] == '正财')
    luck = {name:[rc._stem(c,dm)['ten_god'] for c in x[0]+rc.hidden_stems(x[1])]
            for name,x in zip(('大运','流年'),p[4:6]) if x}
    return dict(正财干=money, 月支按日干=notes.stage(dm,p[1][1]),
                月支按财干=notes.stage(money,p[1][1]),
                日支按财干=notes.stage(money,p[2][1]),
                月柱劫财='劫财' in (info['visible'][1],info['hidden'][1][0]),
                月支帝旺=notes.stage(dm,p[1][1])=='帝旺',
                食神透位=[pos for pos,g in zip('年月日时', info['visible']) if g=='食神'],
                岁运=luck)


@lru_cache(maxsize=32)
def _natal(p):
    calc, summary, raw, base, trace = y._evaluate(p)
    gods = [rc._stem(s, p[2][0])['ten_god'] for s in gx.STEMS]
    actions = {r['id']: comparison._delta(r, base['regime_weights']) for r in raw}
    labels, evidence = comparison._classify(actions, comparison._retention(base, trace), gods, None)
    # Drop every old direction, including the aggregate, before changing H2.
    calc = {k:v for k,v in calc.items() if not k.endswith(('喜', '忌'))}
    paths = {name: _contribution(base, trace, [gods.index(g) for g in group])
             for name, group in [('外部比肩', ('比肩',)), ('印', y.INK), ('正官', ('正官',))]}
    model = dict(strength=summary['strength'], balance=summary['balance'], ranks=summary['ranks'],
                 paths=summary['paths'], impact=_mechanisms(base, trace), top5=summary['top5'], evidence=evidence,
                 labels={k: labels[k] for k in ('五项复核', 'K5')},
                 contribution={k: list(map(y.number, v)) for k,v in paths.items()})
    return calc, model, paths, base['J']


def _observe(p, natal_j):
    if len(p) != 9 or not p[5]:
        return None, None
    slots = gx.validate_and_normalize_pillars(p)[1]
    trace = {}
    base = gx._evaluate_normalized(slots, (), trace=trace)
    peer = _contribution(base, trace, [gx.STEMS.index(p[2][0])], p[6][1])[0]
    change = base['J'] - natal_j
    return (change, peer), dict(delta=y.number(change), peer=y.number(peer),
                              impact=_mechanisms(base, trace, p[6][1]))


def _readings(p, structural, info):
    if len(p) == 3:
        return [structural] * len(MODES), None, None, {}
    calc, model, paths, natal_j = _natal(tuple(p[:4]))
    observed, flow = _observe(p, natal_j)
    common = calc | {k:v for k,v in structural.items() if v is not None}
    dm = p[2][0]
    hidden, visible = info['hidden'], info['visible']
    local = [visible[1], *hidden[2], visible[3], *hidden[3]]
    all_gods = [*visible, *(g for hs in hidden for g in hs)]
    main = [visible[0], visible[1], visible[3], *(hs[0] for hs in hidden)]
    blade = any(notes.stage(dm, x[1]) == '帝旺' for x in p[:4])
    # Only D01 uses this assumption. Determine the store and the clash as one pair.
    store = {'戊子':'辰', '己亥':'辰', '壬午':'戌', '癸巳':'戌'}.get(p[2])
    luck = [x for x in p[4:6] if x]
    found = bool(store and any(x[1] == store for x in p[:4]))
    clash = [x for x in luck if found and frozenset((store, x[1])) in gx.SIX_CLASH]
    common.update(财库=found, 运冲库=bool(clash) if luck else None,
                  原局相配=paths['外部比肩'][0] > 0)
    # No definition of 夫妻相克 in the material. D03 stays an editorial question.
    readings = []
    for mode in MODES:
        strict = mode.endswith('严读')
        labels = model['labels']['K5' if mode.startswith('K5') else '五项复核']
        tags = {g:labels.get(g, '待核') for g in info['positions']}
        f = common | y.preference_facts(tags)
        ink = _presence([f[g+'喜'] for g in y.INK])
        f['印用'] = ink if not strict or min(paths['印']) > 0 else False
        f['时财免劫'] = not y.PEERS.intersection(all_gods if strict else local)
        f['羊刃'] = blade and (not strict or gx.STEMS.index(dm) % 2 == 0)
        f['月刃'] = f['羊刃'] and notes.stage(dm, p[1][1]) == '帝旺'
        f['满财'] = (all(g in y.MONEY for g in main) if strict else
                     all(f[pos+'有财'] for pos in '年月日时'))
        f['行运有利'] = None if observed is None else observed[0] > 0 and (not strict or observed[1] > 0)
        # Resolve only an actual overlap. Absence of a positive sign is not a negative sign.
        if f['弱'] and f['正官喜']:
            gain, support = paths['正官']
            sign = gain if not strict or gain * support > 0 else 0
            if sign:
                f.update(官制已核=sign > 0, 官制受阻=sign < 0)
        readings.append(f)
    return readings, model, flow, dict(store=store, clash=clash,
        local_peers=sorted(y.PEERS.intersection(local)), all_peers=sorted(y.PEERS.intersection(all_gods)))


def _resolve(key, structural, readings):
    # D06 says 再逢 on the month pillar. A blade on the day cannot fill this slot.
    def evaluate(facts):
        if key == '劫刃':
            facts = facts | {'羊刃': facts.get('月刃')}
        r = y.check(key, facts)
        if key == '劫刃':
            r['condition'] = r['condition'].replace('羊刃', '月刃')
            for field in ('missing', 'failed'):
                r[field] = [g.replace('羊刃', '月刃') for g in r[field]]
        return r
    row = evaluate(structural)
    # A direct structural result is independent of the four numerical readings.
    checks = [evaluate(f) for f in readings] if row['status'] == 'U' else [row]*len(MODES)
    states = [r['status'] for r in checks]
    if row['status'] == 'U':
        if 'T' in states:
            row['status'] = 'H' if all(v == 'T' for v in states) else 'V'
        elif 'B' in states or 'L' in states:
            row['status'] = 'B' if 'B' in states else 'L'
        elif all(v == 'F' for v in states):
            row['status'] = 'F'
        row['missing'] = sorted({g for r in checks if r['status']=='U' for g in r['missing']})
        row['failed'] = sorted({g for r in checks for g in r['failed']})
    row['modes'] = ''.join(states)
    return row


def match(pillars, gender='unknown'):
    """Match one chart. Only confirmed structural clauses and unanimous models are grouped."""
    p = tuple(pillars)
    who = y.sex(gender)
    structure, info = y.facts_for(p)
    stages = y.stage_rows(p, gender)
    natal = structure | who
    if notes.stage(p[2][0], p[1][1]) != '帝旺':
        natal['月刃'] = False
    readings, model, flow, scope = _readings(p, natal, info)
    rows = [_resolve(key, natal, readings) for key in y.RULES]
    seat = info['hidden'][2][0]
    heading = 'D%02d' % (y.GODS.index(seat) + 1)
    groups = {}
    for row in rows:
        if row['status'] in ('T', 'H'):
            key = SAME.get(row['key'], row['key'])
            groups.setdefault(key, []).append(row['ref'])
    if '逢财' in groups:
        groups.pop('待运', None)
    # Always retain the actual day heading and palace, even if no conditional verse applies.
    keys = sorted({x.lstrip('!') for r in rows for g in r['condition'].split() for x in g.split('/')})
    facts = {k:[f.get(k) for f in readings] for k in keys}
    return dict(pillars=p, gender=gender, structure=info, stages=stages, seat=seat,
                day_ref=heading, positions=_positions(p, info), facts=facts, scope=scope, model=model, flow=flow,
                groups=groups, rows=rows, counts=dict(Counter(r['status'] for r in rows)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pillars', nargs='+')
    parser.add_argument('--gender', choices=['male','female','unknown'], default='unknown')
    args = parser.parse_args()
    answer = match([None if s == '-' else s for s in args.pillars], args.gender)
    print(json.dumps(dict(modes=MODES, status=STATUS, **answer), ensure_ascii=False, indent=2))
