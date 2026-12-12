"""Offline Y1212 conditional review. The personal chat service does not import this module."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / 'src'), str(HERE.parent / 'llm')]
import bazi_universal_120_v2 as gx
import reading_context as rc
import reading_notes as notes

RULES = {}
for line in (HERE / 'rules/y1212.tsv').read_text(encoding='utf-8').splitlines()[1:]:
    ref, key, kind, condition, topic = line.split('\t')
    if key in RULES:
        raise ValueError(key)
    RULES[key] = (ref, kind, condition, topic)
GODS = notes.DAY_HEADINGS
MONEY = {'正财', '偏财'}
PEERS = {'比肩', '劫财'}
INK = {'正印', '偏印'}
LABEL = {'T':'可核对','U':'缺条件','F':'排除','L':'留档','B':'禁断','H':'模型候选'}


def check(key, facts):
    """Kleene conjunction of disjunctions. Absent facts and explicit None both mean unknown."""
    ref, kind, condition, topic = RULES[key]
    missing, failed = [], []
    for group in condition.split():
        values = []
        for term in group.split('/'):
            v = facts.get(term.lstrip('!'))
            values.append(None if v is None else (not v if term.startswith('!') else v))
        if True not in values:
            (missing if None in values else failed).append(group)
    status = ('F' if failed else 'U' if missing else
              {'禁断':'B', '存疑':'L', '普通':'T'}[kind])
    return dict(ref=ref, key=key, condition=condition, topic=topic, status=status,
                missing=missing, failed=failed)


def sex(gender):
    if gender not in ('male', 'female', 'unknown'):
        raise ValueError('gender must be male, female or unknown')
    return {k: None if gender == 'unknown' else gender == g
            for k, g in [('男', 'male'), ('女', 'female')]}


def stage_rows(p, gender):
    sex(gender)
    rows = []
    for i, x in enumerate(p[:4]):
        name = notes.stage(p[2][0], x[1])
        ref = f'G{notes.STAGES.index(name)+1:02d}'
        tags = []
        if i == 2:
            if ref in notes.SPECIFIC.get(gender, {}):
                tags.append(gender)
            if x in ('丙午','戊午','壬子'):
                tags.append('日刃')
                if gender == 'female':
                    tags.append('日刃关系磨合')
            if x in ('丙申','戊申','壬寅'):
                tags.append('阳干日坐病')
            if name == '长生' and any(y and frozenset([x[1], y[1]]) in gx.SIX_CLASH for y in p[4:6]):
                tags.append('岁运冲日支')
        if i == 3 and name == '临官':
            tags.append('日禄归时')
        rows.append(dict(ref=ref, name=name, slot='年月日时'[i], tags=tags,
                         available=not (name == '衰' and i == 3)))
    return rows


def facts_for(p):
    """Year/month/day/hour are natal. Supplied flow never fills an absent natal god."""
    if len(p) == 3:
        if not all(rc.valid_pillar(x) for x in p):
            raise ValueError('invalid three pillars')
        # Use a legal midnight solely to reuse the year/month validator. It never enters the chart.
        gx.validate_and_normalize_pillars([*p, gx.STEMS[2*(gx.STEMS.index(p[2][0])%5)]+'子'])
    else:
        gx.validate_and_normalize_pillars(p)
    dm, complete = p[2][0], len(p) >= 4
    god = {s:rc._stem(s,dm)['ten_god'] for s in gx.STEMS}
    visible = ['日主' if i==2 else god[x[0]] for i,x in enumerate(p[:4])]
    hidden = [[god[s] for s in rc.hidden_stems(x[1])] for x in p[:4]]
    full = [set(gs) | {v} for v,gs in zip(visible,hidden)]
    counts = Counter(g for pos in full for g in pos)
    def seen(v):
        return True if v else (False if complete else None)
    f = {'时已知':complete, '财':seen(any(counts[g] for g in MONEY)),
         '月临官':notes.stage(dm,p[1][1])=='临官', '食神透':seen('食神' in visible)}
    for g in GODS:
        f[g] = seen(counts[g])
        f[g+'多'] = None if not complete and counts[g] == 1 else counts[g] >= 2
    for i,pos in enumerate('年月日时'[:len(visible)]):
        for g in GODS:
            f[pos+'干'+g] = visible[i] == g
            f[pos+'支'+g] = hidden[i][0] == g
            f[pos+'支含'+g] = g in hidden[i]
            f[pos+g] = g in (visible[i],hidden[i][0])
        f[pos+'有财'] = bool(full[i] & MONEY)
        f[pos+'支含财'] = bool(set(hidden[i]) & MONEY)
    f['四支财'] = False if any(gs[0] not in MONEY for gs in hidden) else (True if complete else None)
    f['邻支含财'] = seen(any(set(hidden[j]) & MONEY for j in (1,3) if j<len(hidden)))
    f['财支六合'] = seen(any(set(hidden[2]) & MONEY and set(hidden[j]) & MONEY
                              and frozenset((p[2][1],p[j][1])) in gx.SIX_COMB
                              for j in (1,3) if j<len(hidden)))
    f['日冲'] = seen(any(frozenset([p[2][1],x[1]]) in gx.SIX_CLASH for x in p[:4]))
    if complete and not any(set(gs)&PEERS for gs in hidden):
        f['藏劫克财'] = False
    if complete and '劫财' not in full[3]:
        f['时劫截财'] = False
    # The same wealth-bearing stem or branch must avoid the day and combine elsewhere.
    if complete:
        partners = []
        for k,sets in enumerate(([{g} for g in visible], list(map(set,hidden)))):
            def combines(i,j):
                a,b = p[i][k],p[j][k]
                return (abs(gx.STEMS.index(a)-gx.STEMS.index(b))==5 if k==0
                        else frozenset((a,b)) in gx.SIX_COMB)
            for i in (0,1,3):
                if '正财' in sets[i] and not combines(i,2):
                    partners.extend(sets[j] for j in (0,1,3) if j!=i and combines(i,j))
        f['财另合'] = bool(partners)
        f['对合比劫'] = any(gs & PEERS for gs in partners)
    luck = [x for x in p[4:6] if x]
    if luck:
        added = {god[s] for x in luck for s in x[0]+rc.hidden_stems(x[1])}
        f.update(运见财=bool(added&MONEY),运见伤官='伤官' in added)
    for src,dst,flag in [('食神','七杀','食制'),('偏印','食神','枭夺食'),('比肩','财','比肩克财')]:
        if f[src] is False or f[dst] is False:
            f[flag] = False
    if f['七杀'] is False or (complete and not INK.intersection(counts)):
        f['印化'] = False
    return f, dict(visible=visible,hidden=hidden,positions=dict(counts),
                   relations=rc._interactions(dict(zip('年月日时',p[:4]))))


def number(x):
    return round(float(x), 9)


def preference_facts(labels):
    """Build all H2 predicates from the currently present gods, including aggregate wealth."""
    f = {}
    for g in GODS:
        for d in '喜忌':
            f[g+d] = None if labels.get(g)=='待核' else labels.get(g)==d
    wealth = MONEY.intersection(labels)
    if wealth and all(f[g+'忌'] for g in wealth):
        f['财忌'] = True
    elif not wealth or any(f[g+'喜'] for g in wealth):
        f['财忌'] = False
    return f


def scores(p):
    return _evaluate(p)[:2]


def _evaluate(p):
    """H1-H3 are research proxies, not published model facts. Use exact arithmetic for all signs."""
    _, slots = gx.validate_and_normalize_pillars(p)
    dm, month = p[2][0], p[1][1]
    fm = slots[6][1] if slots[6] else None
    gods = [rc._stem(s,dm)['ten_god'] for s in gx.STEMS]
    day = gods.index('比肩')
    trace = {}
    base = gx._evaluate_normalized(slots, (), trace=trace)
    def project(*drop):
        u = list(base['u'])
        for g in drop:
            u[gods.index(g)] = trace['day_retained'] if g=='比肩' else 0
        return gx._score_network(u,dm,month,fm)
    def total(vec, group):
        return sum(n for g,n in zip(gods,vec) if g in group)
    def balance(vec):
        return 2*total(vec,PEERS|INK)/sum(vec)-1
    outside = list(base['u'])
    outside[day] -= trace['day_retained']
    external = gx._score_network(outside,dm,month,fm)
    b = [balance(vec) for vec in (base['u'],base['h'],external['h'])]
    sign = 1 if min(b)>0 else -1 if max(b)<0 else 0
    f = {'强':sign>0 if sign else None, '弱':sign<0 if sign else None}
    # A god's own abundance is distinct from how useful adding more of it would be.
    weights = dict(zip(gods,external['h']))
    seen = {rc._stem(s,dm)['ten_god'] for i,x in enumerate(p) if x
            for s in ('' if i==2 else x[0]) + rc.hidden_stems(x[1])}
    rank = {g:1+sum(weights[o]>weights[g] for o in seen) for g in seen}
    for g in gods:
        f[g+'旺'] = rank.get(g,11)<=3
    f['财旺'] = any(f[g+'旺'] for g in MONEY)
    ranked = gx.rank_all_32(p,k=32)
    actions = ranked['actions']
    # Count strictly worse actions. Do not reuse a forward rank in a reversed ranking.
    bottom = {r['id']:1+sum(other['key']<r['key'] for other in actions) for r in actions}
    polarity = {}
    for g in gods:
        stem = gx.STEMS[gods.index(g)]
        a = [r for r in actions if r['symbol']==stem]
        def preference(k):
            if min(r['delta_J'] for r in a)>0 and min(r['rank'] for r in a)<=k:
                return '喜'
            if max(r['delta_J'] for r in a)<0 and min(bottom[r['id']] for r in a)<=k:
                return '忌'
            return '待核'
        flag = preference(5)
        polarity[g] = {'干':stem,'K3':preference(3),'K5':flag,'K7':preference(7),
                       'actions':{r['name']:[r['rank'],bottom[r['id']],number(r['delta_J'])] for r in a}}
    f.update(preference_facts({g:polarity[g]['K5'] for g in seen}))
    row = []
    kill = gods.index('七杀')
    food, resource = ('食神',), ('正印','偏印')
    states = [base, project(*food),project(*resource),project(*food,*resource)]
    for label,group,comparisons in [('食制',food,((0,1),(2,3))),('印化',resource,((0,2),(1,3)))]:
        exists = bool('七杀' in seen and seen.intersection(group))
        details = []
        qualifies = []
        for a,c in comparisons:
            on,off=states[a],states[c]
            suppress = off['h'][kill]-on['h'][kill]
            help_day = on['h'][day]-off['h'][day]
            gain = on['J']-off['J']
            qualifies.append(suppress>0 and gain>0 and (label=='食制' or help_day>0))
            details.append(dict(减杀=number(suppress),扶身=number(help_day),净效用=number(gain)))
        f[label] = False if not exists else True if all(qualifies) else None
        row.append(dict(name=label,exists=exists,decision=f[label],contrasts=details))
    for label,src,dst in [('比肩克财',{'比肩'},MONEY),('枭夺食',{'偏印'},{'食神'}),('财损印',MONEY,INK)]:
        delta = total(project(*src)['h'],dst)-total(base['h'],dst)
        exists=bool(seen&src and seen&dst)
        f[label]=False if not exists else True if delta>0 else None
        row.append(dict(name=label,exists=exists,decision=f[label],target_reduction=number(delta)))
    if len(p)==4:
        # Remove only the specified residual sources. Leave the day stem and conversions fixed.
        for label in ('藏劫克财','时劫截财'):
            u = list(base['u'])
            for slot, layer, idx, mass in trace['retained']:
                if ((label=='藏劫克财' and layer=='B' and gods[idx] in PEERS)
                        or (label=='时劫截财' and slot==3 and gods[idx]=='劫财')):
                    u[idx] -= mass
            changed = tuple(u)!=base['u'] and bool(seen&MONEY)
            off = gx._score_network(u,dm,month,fm)
            delta = total(off['h'],MONEY)-total(base['h'],MONEY)
            f[label] = changed and delta>0
            row.append(dict(name=label,exists=changed,decision=f[label],target_reduction=number(delta)))
        wealth_element = gx.ELEMENTS[(day//2+2)%5]
        f['成财局']=any(len(keys)==3 and elem==wealth_element and amt>0 for _,keys,elem,amt in trace['converted'])
        f['财支合会']=any(len(keys)==3 and 2 in keys and amt>0 and
                          any(j in keys and any(rc._stem(s,dm)['ten_god'] in MONEY
                                                 for s in rc.hidden_stems(p[j][1])) for j in (1,3))
                          for _,keys,elem,amt in trace['converted'])
    return f,dict(balance=list(map(number,b)),strength={1:'偏强候选',-1:'偏弱候选',0:'方向不稳'}[sign],
                  ranks=rank,polarity=polarity,paths=row,
                  states=[dict(J=number(s['J']),杀=number(s['h'][kill]),日=number(s['h'][day]),
                               生扶占比=number(s['rho'])) for s in states],
                  amounts={g:[number(base['u'][i]),number(base['h'][i]),number(external['h'][i])] for i,g in enumerate(gods)},
                  day_retained=number(trace['day_retained']),
                  top5=[r['name'] for r in actions if r['rank']<=5]),actions,base,trace


def review(p, gender, *, numeric=True):
    f,struct = facts_for(p)
    f.update(sex(gender))
    stages=stage_rows(p,gender)
    calc,summary = scores(p[:4]) if numeric and len(p)>=4 else ({},None)
    combined = calc | {k:v for k,v in f.items() if v is not None}
    rows=[]
    for key in RULES:
        r=check(key,f)
        candidate=check(key,combined)
        if r['status']=='U' and candidate['status']=='T':
            r['status']='H'
        r['simulation']=candidate['status']
        rows.append(r)
    # Report a separate observation. Do not let a transiting god replace a natal seat.
    flow = scores(p)[1] if numeric and len(p)==9 and p[5] else None
    return dict(pillars=p,gender=gender,structure=struct,stages=stages,
                model=summary,flow=flow,rows=rows)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pillars',nargs='+')
    parser.add_argument('--gender',choices=['unknown','female','male'],default='unknown')
    parser.add_argument('--structure-only',action='store_true')
    args=parser.parse_args()
    print(json.dumps(review([None if x=='-' else x for x in args.pillars],args.gender,
                            numeric=not args.structure_only),ensure_ascii=False,indent=2))
