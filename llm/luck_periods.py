"""Dates of the ten-year periods using the app's minute-based (sect 2) Yun convention."""
import calendar
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfo

BEIJING = timezone(timedelta(hours=8))
STEMS = '甲乙丙丁戊己庚辛壬癸'
BRANCHES = '子丑寅卯辰巳午未申酉戌亥'
CYCLE = tuple(STEMS[n % 10] + BRANCHES[n % 12] for n in range(60))


@lru_cache(maxsize=1)
def lunar_months():
    return json.loads(Path(__file__).with_name('lunar_months.json').read_text())


def birth_date(profile):
    if profile.get('date_known') is False:
        raise ValueError('unknown birth date')
    year, month, day = (profile[k] for k in ('year', 'month', 'day'))
    if profile['calendar'] == 'solar':
        return date(year, month, day)
    if profile['calendar'] != 'lunar':
        raise ValueError('invalid calendar')
    first, lengths = lunar_months()[str(year)]
    ordinal, offset = 0, 0
    for length in lengths:
        if length > 0:
            ordinal += 1
        if ordinal == month and (length < 0) == profile.get('leap_month', False):
            if not 1 <= day <= abs(length):
                raise ValueError('invalid lunar day')
            return date.fromisoformat(first) + timedelta(days=offset + day - 1)
        offset += abs(length)
    raise ValueError('invalid lunar month')


def shift_months(moment, months):
    year, month = divmod(moment.year * 12 + moment.month - 1 + months, 12)
    month += 1
    return moment.replace(year=year, month=month, day=min(moment.day, calendar.monthrange(year, month)[1]))


_NOT_SUPPLIED = object()


def timeline(profile, now, *, expected_luck=_NOT_SUPPLIED, resolved_birth=None):
    """Derive the period boundaries; corroborate the app's current pillar when supplied."""
    from reading_context import TERM_TIMES, calendar_periods
    if (not isinstance(profile, dict) or profile.get('hour_known') is not True
            or profile.get('gender') not in ('male', 'female') or now.tzinfo is None):
        return None
    try:
        local_zone = ZoneInfo(profile['birth_timezone'])
        # A saved shape uses the same first occurrence as Calendar.date(from:).
        # General readings without a resolved instant still reject ambiguous wall times.
        birth = resolved_birth
        if birth is None:
            birth = datetime.combine(birth_date(profile), datetime.min.time()).replace(
                hour=profile['hour'], minute=profile['minute'], tzinfo=local_zone)
            if birth.replace(fold=1).utcoffset() != birth.utcoffset():
                return None
        china = birth.astimezone(BEIJING)
        if china.astimezone(local_zone).replace(tzinfo=None) != birth.replace(tzinfo=None) or birth > now:
            return None
        pos = bisect_right(TERM_TIMES, china.timestamp())
        if not 0 < pos < len(TERM_TIMES):
            return None
        at_birth = calendar_periods(china)
        natal_year = at_birth['year'][0]
        natal_month = at_birth['month'][0]
        if profile['pillars']['year'] != natal_year or profile['pillars']['month'] != natal_month:
            return None
        forward = (STEMS.index(natal_year[0]) % 2 == 0) == (profile['gender'] == 'male')
        term = int(TERM_TIMES[pos if forward else pos - 1] // 60)
        minutes = abs(term - int(china.timestamp() // 60))
        years, remaining = divmod(minutes, 4320)
        months, remaining = divmod(remaining, 360)
        days, remaining = divmod(remaining, 12)
        start = shift_months(shift_months(china, 12 * years), months) + timedelta(
            days=days, hours=remaining * 2)
    except (KeyError, IndexError, ValueError, TypeError, OverflowError):
        return None
    base = CYCLE.index(natal_month)
    local_now = now.astimezone(BEIJING)
    def step(number):
        return {
            'pillar': CYCLE[(base + (number if forward else -number)) % 60],
            'starts_at': shift_months(start, 120 * (number - 1)).astimezone(local_zone).isoformat(),
            'ends_before': shift_months(start, 120 * number).astimezone(local_zone).isoformat(),
        }
    number = 0
    if local_now >= start:
        number = (local_now.year - start.year) // 10 + 1
        if local_now < shift_months(start, 120 * (number - 1)):
            number -= 1
    current = step(number) if number else None
    if expected_luck is not _NOT_SUPPLIED and (current['pillar'] if current else None) != expected_luck:
        return None
    return dict(direction='顺行' if forward else '逆行', timezone=local_zone.key,
                first_starts_at=start.astimezone(local_zone).isoformat(), current=current,
                previous=step(number - 1) if number > 1 else None, next=step(number + 1))
