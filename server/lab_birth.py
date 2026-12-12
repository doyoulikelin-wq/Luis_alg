"""Birth selectors and test-only profiles using the App's calendar and place tables."""
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

import luck_periods
import reading_context
from storage import Fault


PLACE = ('birth_country', 'birth_province', 'birth_city', 'birth_district')
FORM = ('calendar', 'year', 'month', 'day', 'leap_month', 'hour_known', 'hour', 'minute', 'gender', *PLACE)


@lru_cache(maxsize=1)
def regions():
    result = {}
    for filename in ('birth-regions.json', 'birth-world.json'):
        result.update(json.loads(Path(__file__).with_name(filename).read_text(encoding='utf-8')))
    return result


def options(country=None):
    table = regions()
    if country is not None:
        if country not in table:
            raise Fault(400, 'invalid_country', '请重新选择出生国家或地区。')
        return {'regions':table[country]}
    return {'countries':list(table), 'regions':table['CN'], 'lunar_months':luck_periods.lunar_months(),
            'max_year':datetime.now(luck_periods.BEIJING).year}


def test_profile(raw):
    if not isinstance(raw, dict) or raw.keys() - set(FORM):
        raise Fault(422, 'invalid_birth', '请按出生信息表单填写。')
    profile = dict(raw)
    if profile.get('hour_known') is False:
        profile.update(hour=12, minute=0)
    if (profile.get('calendar') not in ('lunar','solar') or profile.get('gender') not in ('male','female','')
            or type(profile.get('leap_month')) is not bool or type(profile.get('hour_known')) is not bool
            or (profile['calendar'] == 'solar' and profile['leap_month'])
            or any(type(profile.get(k)) is not int or not low <= profile[k] <= high
                   for k,low,high in (('year',1901,2100),('month',1,12),('day',1,31),('hour',0,23),('minute',0,59)))):
        raise Fault(422, 'invalid_birth', '请核对历法、出生日期、时间和性别。')

    # Derive both zone and location from the chosen hierarchy, never from a browser clock or supplied coordinates.
    place = regions()
    for field in PLACE:
        key = profile.get(field)
        if not isinstance(key, str) or key not in place:
            raise Fault(422, 'invalid_birthplace', '请重新选择完整的出生地。')
        place = place[key]
    names = list(dict.fromkeys(profile[k] for k in PLACE[1:] if profile[k]))
    label = ''.join(names) if profile['birth_country'] == 'CN' else ', '.join([*names, profile['birth_country']])
    profile.update(birthplace=label, birth_timezone=place['zone'], birth_longitude=place['longitude'])
    try:
        local = reading_context.local_birth_time(profile)
    except (KeyError,ValueError,ZoneInfoNotFoundError):
        raise Fault(422, 'invalid_birth', '请核对出生日期、闰月与时区。') from None
    now = datetime.now(local.tzinfo)
    if local.date() > now.date() or (profile['hour_known'] and local > now):
        raise Fault(422, 'future_birth', '出生时间不能晚于出生地当前时间。')
    return profile
