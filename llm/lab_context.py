"""Assemble the model input and earlier turns for an isolated lab session."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import luck_periods
import reading_context
import storage as db
from storage import Fault

POSITIONS = ('year', 'month', 'day', 'hour')


def normalize_pillars(raw):
    if not isinstance(raw, dict) or raw.keys() - set(POSITIONS):
        raise Fault(422, 'invalid_pillars', '请输入年、月、日柱，时柱可留空。')
    result = {k: raw[k] for k in POSITIONS if raw.get(k) not in ('', None)}
    if result and (set(POSITIONS[:3]) - result.keys() or not all(map(reading_context.valid_pillar, result.values()))):
        raise Fault(422, 'invalid_pillars', '请核对年、月、日柱及可选的时柱，每项应为六十甲子中的干支。')
    return result


def civil_pillars(local):
    # Same sect-1 civil day used by CalendarResources/guigui-calendar.js: 23:00 opens the next day.
    periods = reading_context.calendar_periods(local)
    if not periods:
        return {}
    day_index = (local.date() - date(2000, 1, 7)).days + int(local.hour == 23)
    hour_branch = ((local.hour + 1) // 2) % 12
    return {'year': periods['year'][0], 'month': periods['month'][0],
            'day': luck_periods.CYCLE[day_index % 60],
            'hour': luck_periods.STEMS[(2 * (day_index % 5) + hour_branch) % 10] + luck_periods.BRANCHES[hour_branch]}


def birth_pillars(profile):
    if not profile:
        return {}
    try:
        known = profile.get('hour_known') is True
        local = reading_context.local_birth_time(profile)
        if local.replace(fold=1).utcoffset() != local.utcoffset():
            return {}
        values = civil_pillars(local)
        if not known:
            values.pop('hour', None)
        return values
    except (KeyError, ValueError, TypeError, OverflowError):
        return {}


def saved_pillars(profile):
    if profile and profile.get('pillars'):
        try:
            saved = normalize_pillars(profile['pillars'])
            if profile.get('hour_known') is False:
                saved.pop('hour', None)
            elif 'hour' not in saved:
                derived = birth_pillars(profile)
                if saved and all(derived.get(k) == v for k,v in saved.items()):
                    return derived
            if saved:
                return saved
        except Fault:
            pass
    return birth_pillars(profile)


def chart_input(profile, pillars, source, zone, now, *, manual_gender=''):
    if not pillars:
        return (profile if source == 'saved_profile' else None), None, None
    has_birth = source in ('saved_profile','birth') and bool(profile)
    active = (dict(profile) if has_birth else {}) | {
        'pillars': pillars, 'hour_known': 'hour' in pillars}
    if source == 'manual' and manual_gender:
        active['gender'] = manual_gender
    if 'hour' not in pillars:
        return active, None, None
    native = {'schema':'core-yongshen-input-0.1','input_origin':'external_pillars','pillars':pillars,'samples':[]}
    if not has_birth or birth_pillars(profile) != pillars:
        return active, native, None
    flow = civil_pillars(now.astimezone(zone))
    schedule = luck_periods.timeline(active, now)
    if not (flow and schedule):
        return active, native, None
    current = schedule['current']
    flow['luck'] = current['pillar'] if current else None
    native['samples'].append({'at':db.stamp(now.timestamp()),'pillars':flow})
    local = now.astimezone(zone)
    # A short upper bound also covers civil clock transitions. Near such a change,
    # check each minute (current IANA civil transitions are minute-aligned).
    next_minute = now.replace(second=0,microsecond=0) + timedelta(minutes=1)
    end = now + timedelta(minutes=5)
    for i in range(5):
        boundary = next_minute + timedelta(minutes=i)
        wall = boundary.astimezone(zone)
        if wall.utcoffset() != local.utcoffset() or wall.date()!=local.date() or (wall.hour+1)//2 != (local.hour+1)//2:
            end = min(end, boundary)
            break
    for kind in ('year','month'):
        end = min(end, datetime.fromtimestamp(reading_context.TERM_TIMES[reading_context.calendar_periods(now)[kind][2]], timezone.utc))
    end = min(end, datetime.fromisoformat(current['ends_before'] if current else schedule['first_starts_at']))
    return active, native, {'timezone':zone.key,'valid_until':db.stamp(end.timestamp())}


def test_memory(con, sid, revision, before):
    rows = con.execute("SELECT user,coalesce(assistant || char(10) || detail,assistant) AS assistant,created_at,answered_at "
                       "FROM lab_turns WHERE session_id=? AND revision=? "
                       "AND status='completed' AND seq<? ORDER BY seq DESC LIMIT 40", (sid,revision,before))
    pairs = []
    used = 0
    for row in rows:
        pair = [{'role':role,'content':value,'at':at,'thread':sid,'is_current':True} for role,value,at in (
            ('user',row['user'],row['created_at']), ('assistant',row['assistant'],row['answered_at']))]
        cost = sum(len(m['content']) + 96 for m in pair)
        if used + cost > 48000 and pairs:
            break
        used += cost
        pairs.append(pair)
    return {'archive': [message for pair in reversed(pairs) for message in pair]}
