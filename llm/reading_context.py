"""Structured chart facts for narrative readings. The client's natal chart is the source of the pillars."""
from bisect import bisect_right
from datetime import datetime, timezone
from itertools import combinations
import json
from pathlib import Path

_STEMS = '甲乙丙丁戊己庚辛壬癸'
_BRANCHES = '子丑寅卯辰巳午未申酉戌亥'
_ELEMENTS = '木火土金水'
# App's LunarUtil.ZHI_HIDE_GAN and GX v2.1 HIDDEN_SHARES, in principal-qi order.
_HIDDEN = dict(zip(_BRANCHES, ('癸','己癸辛','甲丙戊','乙','戊乙癸','丙庚戊',
                              '丁己','己丁乙','庚壬戊','辛','戊辛丁','壬甲')))
_TEN_GODS = (('比肩','劫财'), ('食神','伤官'), ('偏财','正财'), ('七杀','正官'), ('偏印','正印'))
_POSITIONS = {'year':'年柱', 'month':'月柱', 'day':'日柱', 'hour':'时柱'}
_PERIOD_LABELS = {'luck':'大运', 'year':'流年', 'month':'流月', 'day':'流日', 'hour':'流时'}
_SEASONS = dict(zip('寅卯辰巳午未申酉戌亥子丑',
                   ('孟春','仲春','季春','孟夏','仲夏','季夏','孟秋','仲秋','季秋','孟冬','仲冬','季冬')))
_PAIRINGS = {frozenset(chars): label for label, pairs in (
    ('六冲', ('子午','丑未','寅申','卯酉','辰戌','巳亥')),
    ('六合', ('子丑','寅亥','卯戌','辰酉','巳申','午未')),
    ('六害', ('子未','丑午','寅巳','卯辰','申亥','酉戌'))) for chars in pairs}
_TRIPLES = {frozenset(chars):label for label,chars in (
    ('三合木局三支齐备','亥卯未'), ('三合火局三支齐备','寅午戌'), ('三合金局三支齐备','巳酉丑'),
    ('三合水局三支齐备','申子辰'), ('三会木方三支齐备','寅卯辰'), ('三会火方三支齐备','巳午未'),
    ('三会金方三支齐备','申酉戌'), ('三会水方三支齐备','亥子丑'))}
_JIE = json.loads(Path(__file__).with_name('solar_terms.json').read_text(encoding='utf-8'))
START_YEAR = _JIE['start_year']
TERM_NAMES = tuple(_JIE['term_names'])
TERM_TIMES = tuple(ts for row in _JIE['years'] for ts in row)


def valid_pillar(value):
    return (isinstance(value, str) and len(value) == 2 and value[0] in _STEMS and value[1] in _BRANCHES
            and _STEMS.index(value[0]) % 2 == _BRANCHES.index(value[1]) % 2)


def hidden_stems(branch):
    return _HIDDEN[branch]


def _stem(stem, master):
    idx, base = _STEMS.index(stem), _STEMS.index(master)
    return {'stem':stem, 'element':_ELEMENTS[idx // 2], 'polarity':('阳','阴')[idx % 2],
            'ten_god':_TEN_GODS[(idx // 2 - base // 2) % 5][(idx - base) % 2]}


def _pillar(value, master):
    return {'ganzhi':value, 'stem':_stem(value[0], master), 'branch':value[1],
            'hidden_stems':[_stem(s, master) for s in hidden_stems(value[1])]}


def _interactions(positions, focus=None):
    """Pairs report the literal positions; a combination alone never proves transformation."""
    rows = []
    for (ak, a), (bk, b) in combinations(positions.items(), 2):
        if focus is not None and focus not in (ak, bk):
            continue
        pairs = []
        if abs(_STEMS.index(a[0]) - _STEMS.index(b[0])) == 5:
            pairs.append(('天干五合', a[0]+b[0]))
        if a[1] == b[1]:
            pairs.append(('同支', a[1]+b[1]))
        else:
            pair = _PAIRINGS.get(frozenset((a[1], b[1])))
            if pair:
                pairs.append((pair, a[1]+b[1]))
        rows.extend({'positions':[ak, bk], 'relation':label, 'characters':chars} for label,chars in pairs)
    for triple in combinations(positions, 3):
        if focus is not None and focus not in triple:
            continue
        chars = ''.join(positions[key][1] for key in triple)
        label = _TRIPLES.get(frozenset(chars))
        if label:
            rows.append({'positions':list(triple), 'relation':label, 'characters':chars})
    return rows


def local_birth_time(profile):
    from luck_periods import birth_date
    from zoneinfo import ZoneInfo
    when = datetime.combine(birth_date(profile), datetime.min.time(),
                            ZoneInfo(profile['birth_timezone']))
    if profile.get('hour_known') is True:
        return when.replace(hour=profile['hour'], minute=profile['minute'])
    return when.replace(hour=12)


def calendar_periods(at):
    """Solar-term year and month in force at an instant, plus their exact UTC boundaries."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError('An observation must include its timezone')
    index = bisect_right(TERM_TIMES, at.timestamp()) - 1
    # The surrounding Lichuns are necessary for a complete year range.
    lichun_index = 1 + ((index - 1) // 12) * 12
    if lichun_index < 0 or lichun_index + 12 >= len(TERM_TIMES):
        return {}
    year = START_YEAR + lichun_index // 12
    year_cycle = (year - 4) % 60
    m = index - lichun_index  # 寅=0, 卯=1, …, 丑=11
    return {
        'year': (_STEMS[year_cycle % 10] + _BRANCHES[year_cycle % 12], lichun_index, lichun_index + 12),
        'month': (_STEMS[(2 * (year_cycle % 5) + 2 + m) % 10] + _BRANCHES[(m + 2) % 12], index, index + 1),
    }


def _boundaries(start_index, end_index, zone):
    return {'starts_at':datetime.fromtimestamp(TERM_TIMES[start_index], zone).isoformat(),
            'until_exclusive':datetime.fromtimestamp(TERM_TIMES[end_index], zone).isoformat(),
            'starts_on_term':TERM_NAMES[start_index % 12], 'ends_on_term':TERM_NAMES[end_index % 12]}


def solar_months(year, zone, natal):
    """Twelve Jie intervals from Lichun, plus the two carry-over intervals in January."""
    start = (year - START_YEAR) * 12 + 1
    label = f'{year}年十二流月'
    if start < 2 or start + 12 >= len(TERM_TIMES):
        return {'status':'unavailable', 'requested_period':label}
    master = natal['day_master']['stem']
    positions = {_POSITIONS[k]:p['ganzhi'] for k,p in natal['pillars'].items()}
    rows = []
    for i in range(start - 2, start + 12):
        at = datetime.fromtimestamp(TERM_TIMES[i], zone)
        periods = calendar_periods(at)
        annual, monthly = periods['year'][0], periods['month'][0]
        positions.update(流年=annual, 流月=monthly)
        rows.append({**_boundaries(i,i+1,zone), 'year':annual, 'ganzhi':monthly,
                     'ten_god':_stem(monthly[0], master)['ten_god'],
                     'interactions':_interactions(positions,'流月')})
    return {'status':'ready', 'requested_period':label, 'year':rows[2]['year'],
            'before_lichun':rows[:2], 'solar_months':rows[2:]}


def _civil_segments(at, kind, master, natal_positions):
    """Map the requested local civil year/month, including the part before the first Jie."""
    if kind == 'year':
        start, end = at.replace(month=1,day=1), at.replace(year=at.year+1,month=1,day=1)
    else:
        start = at.replace(day=1)
        end = (at.replace(year=at.year+1,month=1,day=1) if at.month == 12
               else at.replace(month=at.month+1,day=1))
    cursor = start.replace(hour=0, minute=0, second=0, microsecond=0)
    end = end.replace(hour=0, minute=0, second=0, microsecond=0)
    result = []
    while cursor < end:
        periods = calendar_periods(cursor)
        if not periods:
            return []
        pillar, _, change = periods[kind]
        upper = min(datetime.fromtimestamp(TERM_TIMES[change], at.tzinfo), end)
        positions = dict(natal_positions)
        if kind == 'month':
            positions['流年'] = periods['year'][0]
        positions[_PERIOD_LABELS[kind]] = pillar
        result.append({'starts_at':cursor.isoformat(), 'until_exclusive':upper.isoformat(),
                       'pillar':_pillar(pillar, master),
                       **({'year':positions['流年']} if kind == 'month' else {}),
                       'interactions':_interactions(positions, _PERIOD_LABELS[kind])})
        cursor = upper
    return result


def _sample_time(flow, observed_at, now, periods):
    """Return the observation in the caller's clock if the term and time window still match."""
    if not periods or not isinstance(flow, dict) or not isinstance(observed_at, str):
        return None
    try:
        sampled = datetime.fromisoformat(observed_at.replace('Z', '+00:00'))
        if sampled.utcoffset() is None:
            return None
        age = now.timestamp() - sampled.timestamp()
        sampled = sampled.astimezone(now.tzinfo)
    except (TypeError, ValueError, OverflowError):
        return None
    if (not 0 <= age < 3 * 3600 or sampled.utcoffset() != now.utcoffset()
            or not all(flow.get(k) == periods[k][0] for k in ('year','month'))
            or calendar_periods(sampled) != periods
            or 'luck' not in flow or (flow['luck'] is not None and not valid_pillar(flow['luck']))):
        return None
    return sampled


def build(profile, focuses, *, flow=None, observed_at=None, now=None):
    """Use saved natal pillars. The caller may supply a GX-echoed, freshness-checked flow."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('An observation must include its timezone')
    result = {'status':'unavailable', 'natal':{}, 'periods':{}, 'limits':[]}
    if not isinstance(profile, dict):
        result['limits'].append('没有已保存的出生盘。')
        return result
    saved = profile.get('pillars')
    known = profile.get('hour_known') is True
    slots = ('year','month','day','hour') if known else ('year','month','day')
    if not isinstance(saved,dict) or not all(valid_pillar(saved.get(k)) for k in slots):
        result['limits'].append('当前档案缺少可核对的本命干支。')
        return result

    master = saved['day'][0]
    natal = {k:_pillar(saved[k], master) for k in slots}
    natal['day']['stem']['ten_god'] = '日主'
    positions = {_POSITIONS[k]:saved[k] for k in slots}
    branch = saved['month'][1]
    month_command = {'branch':branch, 'season':_SEASONS[branch], 'main_qi':natal['month']['hidden_stems'][0]}
    roots = [dict(position=_POSITIONS[k], stem=item['stem']) for k in slots for item in natal[k]['hidden_stems']
             if item['element'] == natal['day']['stem']['element']]
    revealed = {item['stem']:[_POSITIONS[k] for k in slots if saved[k][0] == item['stem']]
                for item in natal['month']['hidden_stems']}
    result.update(status='ready', natal={'pillars':natal, 'day_master':natal['day']['stem'],
                  'month_command':month_command, 'day_master_element_roots':roots,
                  'month_hidden_stems_visible_at':revealed, 'interactions':_interactions(positions)})
    if profile.get('gender') in ('male', 'female'):
        result['natal']['gender'] = profile['gender']
    if not known:
        result['limits'].append('时柱未知，按已有三柱核对，不能由此推定出生在白天或夜间。晚子时或交节附近可能改动日柱或年月柱。')

    requested = [kind for kind in _PERIOD_LABELS if kind in focuses]
    if not requested and not flow:
        return result
    periods = calendar_periods(now)
    # The client and the table use the identical astronomical source. A mismatch
    # means we also cannot safely attach its personal luck period to this instant.
    sampled = _sample_time(flow, observed_at, now, periods) if known else None
    luck = flow['luck'] if sampled else None
    if sampled:
        # Reuse the same sect-1 local clock that checks the five-layer orbit in iOS.
        from shape_context import civil_pillars
        civil = civil_pillars(sampled)
        if civil == civil_pillars(now) and all(flow.get(k) == v for k, v in civil.items()):
            result['observation'] = {
                'at':observed_at, 'local_at':sampled.isoformat(),
                'pillars':{k:flow[k] for k in _PERIOD_LABELS},
                'luck_status':'ready' if luck else 'before_first_luck',
            }
    for kind in requested:
        if kind == 'luck':
            if not sampled:
                result['periods']['luck'] = {'status':'unavailable'}
                result['limits'].append('没有可核对的本人当前大运干支或交运时间。')
                continue
            luck_info = {'status':'ready' if luck else 'before_first_luck', 'observed_at':observed_at}
            if luck:
                luck_info.update(pillar=_pillar(luck,master), interactions=_interactions(
                    {**positions,'大运':luck}, '大运'))
            from luck_periods import timeline
            schedule = timeline(profile, now, expected_luck=luck)
            if schedule:
                luck_info['timeline'] = schedule
            result['periods']['luck'] = luck_info
            continue
        if kind in ('day', 'hour'):
            if 'observation' not in result:
                result['periods'][kind] = {'status':'unavailable'}
                result['limits'].append('没有可核对的本次观测'+_PERIOD_LABELS[kind]+'。')
                continue
            layer = _PERIOD_LABELS[kind]
            context = dict(positions)
            for key, label in _PERIOD_LABELS.items():
                if flow[key]:
                    context[label] = flow[key]
                if key == kind:
                    break
            result['periods'][kind] = {
                'status':'ready', 'pillar':_pillar(flow[kind], master), 'observed_at':observed_at,
                'interactions':_interactions(context, layer),
            }
            continue
        if kind not in periods:
            result['periods'][kind] = {'status':'unavailable'}
            result['limits'].append('该时点超出现有节气历范围。')
            continue
        value, left, right = periods[kind]
        layer = _PERIOD_LABELS[kind]
        background = {}
        if luck:
            background['大运'] = luck
        if kind == 'month':
            background['流年'] = periods['year'][0]
        facts = {'status':'ready', 'pillar':_pillar(value,master), 'as_of':now.isoformat(),
                 **_boundaries(left,right,now.tzinfo),
                 'interactions':_interactions({**positions,**background,layer:value}, layer),
                 'civil_window':{'segments':_civil_segments(now, kind, master, positions)}}
        if background:
            facts['background_at_observation'] = background
        result['periods'][kind] = facts
    return result
