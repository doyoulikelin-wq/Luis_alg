"""Validate saved birth details and select the fields needed for a reply."""
from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import luck_periods
import reading_context
from storage import Fault


def missing_birth_fields(profile):
    """App eligibility uses saved inputs only, never client-supplied derived pillars."""
    p = profile or {}
    missing = []
    try:
        birthday = luck_periods.birth_date(p)
    except (KeyError, TypeError, ValueError):
        birthday = None
    if not birthday:
        missing.append('出生日期')
    has_clock = (p.get('hour_known') is True and type(p.get('hour')) is int and 0 <= p['hour'] < 24
                 and type(p.get('minute')) is int and 0 <= p['minute'] < 60)
    try:
        zone = ZoneInfo(p.get('birth_timezone') or '')
    except (ZoneInfoNotFoundError, ValueError):
        zone = None
    if birthday and has_clock and zone:
        local = datetime.combine(birthday, datetime.min.time(), zone).replace(hour=p['hour'], minute=p['minute'])
        # During a DST gap this wall time never occurred.
        has_clock = local.astimezone(timezone.utc).astimezone(zone) == local
    if not has_clock:
        missing.append('出生时分')
    if p.get('gender') not in ('male', 'female'):
        missing.append('性别')
    country = p.get('birth_country')
    if country:
        parts = ('birth_province','birth_city','birth_district') if country == 'CN' else ('birth_province','birth_city')
        if not all((p.get(key) or '').strip() for key in parts):
            return missing + ['出生地区']
    if not (p.get('birthplace') or '').strip():
        return missing + ['出生地']
    if not zone:
        missing.append('出生时区')
    longitude = p.get('birth_longitude')
    if type(longitude) not in (float,int) or not -180 <= longitude <= 180:
        missing.append('出生地经度')
    return missing


def birth_notice(missing):
    note = '生辰资料还缺少' + '、'.join(missing) + '，暂时没法按你的命盘解读。'
    if '出生地经度' in missing:
        note += '可以在生辰资料里填写详细地址，点「确认经度」。'
    return note


def require_birth(profile):
    missing = missing_birth_fields(profile)
    if missing:
        raise Fault(422,'incomplete_profile',birth_notice(missing))


def model_profile(profile):
    """Project just birth settings, including valid zero values, for the reply model."""
    profile = profile or {}
    fields = ('calendar', 'year', 'month', 'day', 'leap_month', 'hour_known',
              'birthplace', 'birth_timezone', 'birth_longitude', 'gender')
    positions = ('year', 'month', 'day')
    if profile.get('hour_known') is True:
        fields += ('hour', 'minute')
        positions += ('hour',)
    facts = {k: profile[k] for k in fields if profile.get(k) is not None}
    pillars = profile.get('pillars')
    if isinstance(pillars, dict):
        facts['pillars'] = {k: pillars[k] for k in positions if reading_context.valid_pillar(pillars.get(k))}
    return facts


def profile_answer(profile, fields, question='', username=None):
    fields=list(fields) if isinstance(fields,list) else []
    pieces=[]
    if 'username' in fields:
        pieces.append('你的用户名是'+username if username else '这里没有可核对的用户名')
        if all(field == 'username' for field in fields):
            return pieces[0]+'。'
    if not profile:
        return '。'.join(pieces+['我这里还没有你保存的出生资料'])+'。'
    if re.search(r'日主|日元|日干',question):
        if 'pillars' in fields and not re.search(r'四柱|三柱|八个字|各柱|全部干支|全档案',question):
            fields.remove('pillars')
        if 'day_master' not in fields:
            fields.append('day_master')
    if not fields and re.search(r'性别|是男是女|男的还是女的',question):
        fields = ['gender']
    if 'all' in fields or (not fields and (not question or re.search(r'档案|资料|基本信息|都填|有哪些',question))):
        fields = ['date','time','place','zone','longitude','gender','pillars']
    if 'place' in fields:
        pieces.append('你保存的出生地是'+profile['birthplace'] if profile.get('birthplace') else '出生地尚未填写')
    calendar={'solar':'公历','lunar':'农历'}.get(profile.get('calendar'))
    if 'date' in fields:
        if calendar and {'year','month','day'} <= profile.keys():
            leap='闰' if profile.get('leap_month') else ''
            pieces.append(f"档案中的生日是{calendar}{profile['year']}年{leap}{profile['month']}月{profile['day']}日")
        else:
            pieces.append('出生日期尚未填写')
    elif 'calendar' in fields:
        pieces.append('生日用的是'+calendar if calendar else '出生历法尚未填写')
    if 'leap_month' in fields and 'date' not in fields:
        if calendar == '公历':
            pieces.append('公历日期不分闰月')
        elif 'leap_month' in profile:
            pieces.append('保存的是农历闰月' if profile['leap_month'] else '保存的是农历平月')
        else:
            pieces.append('没有可核对的闰月记录')
    if 'time' in fields:
        pieces.append(f"出生时间是当地 {profile['hour']:02d}:{profile['minute']:02d}"
                      if profile.get('hour_known') and {'hour','minute'} <= profile.keys() else '出生钟点尚未填写')
    if 'zone' in fields:
        pieces.append('记录的时区是 '+profile['birth_timezone'] if profile.get('birth_timezone') else '出生时区尚未填写')
    if 'longitude' in fields:
        longitude=profile.get('birth_longitude')
        if longitude is None:
            pieces.append('出生地经度尚未填写')
        else:
            direction='东经' if longitude>0 else '西经' if longitude<0 else ''
            pieces.append(f'保存的出生地经度是{direction}{abs(longitude)}°')
    if 'gender' in fields:
        gender = {'male':'男','female':'女'}.get(profile.get('gender'))
        pieces.append('你在设置里填的排运性别是'+gender if gender else '排运性别尚未填写')
    if 'day_master' in fields:
        natal = reading_context.build(profile,())['natal']
        if natal:
            master = natal['day_master']
            pieces.append(f"你的日主是{master['stem']}{master['element']}，在基本排盘的日柱天干")
        else:
            pieces.append('档案里暂时没有可核对的日柱')
    if 'pillars' in fields:
        data=profile.get('pillars') or {}
        available=['年柱'+data['year'],'月柱'+data['month'],'日柱'+data['day']] if {'year','month','day'}<=data.keys() else []
        if profile.get('hour_known') and data.get('hour'):available.append('时柱'+data['hour'])
        elif profile.get('hour_known') is False:available.append('时柱未知')
        pieces.append('、'.join(available) if available else '档案里暂时没有排出的干支')
    return '。'.join(pieces)+'。' if pieces else '你想回看档案里的哪一项？'
