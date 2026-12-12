"""Adapt both input contracts to the same exact GX ranking and evidence model."""
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
import json
import re

from bazi_universal_120_v2 import (
    encode_vector_210, nine_pillars_from_datetimes, rank_all_32,
    validate_and_normalize_pillars,
)

SCHEMA = 'gx-universal-input-2.1'
LEGACY_WIRE = 'core-yongshen-input-0.1'
VERSION = 'GX-120-TOPK-V2.1'
SPEC_SHA = '37d76539545643eb5ad1710f05383eb205a265137c1b0ac375fdbb352767cb83'
FOUR = ('year', 'month', 'day', 'hour')
FIVE = ('luck', *FOUR)
MAX_SAMPLES = 32


def fields(value, required, optional=()):
    if not isinstance(value, dict) or set(required) - value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError('字段缺失或多余，必填 ' + ', '.join(required) + '，可选 ' + ', '.join(optional))
    return value


def instant(value):
    if not isinstance(value, str) or 'T' not in value or len(value) > 45:
        raise ValueError('at 需要带时区的 ISO 8601 日期时间')
    try:
        dt = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
    except ValueError as exc:
        raise ValueError('at 需要带时区的 ISO 8601 日期时间') from exc
    if dt.utcoffset() is None:
        raise ValueError('at 缺少时区')
    return dt


def angle(value, name):
    if type(value) is int:
        return value
    if not isinstance(value, str) or len(value) > 80 or not re.fullmatch(
            r'[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?|[0-9]+/[0-9]+)', value):
        raise ValueError(name + ' 需要整数或精确的十进制或分数字符串')
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(name + ' 不是有效有理数') from exc


def meridian(point, dt):
    if 'meridian' in point:
        value = angle(point['meridian'], 'meridian')
        if not -360 < value < 360:
            raise ValueError('meridian 超出民用时区的经线范围')
        return value
    return Fraction(dt.utcoffset() // timedelta(microseconds=1), 240_000_000)


def points(value):
    if not isinstance(value, list) or len(value) > MAX_SAMPLES:
        raise ValueError('一次最多支持 32 个观察点')
    return value


def calendar_states(request):
    birth = fields(request['birth'], ('at', 'longitude', 'gender'), ('meridian',))
    dt = instant(birth['at'])
    lon = angle(birth['longitude'], 'longitude')
    options = {'tz_meridian_deg': meridian(birth, dt), 'zi_mode': request.get('zi_mode', 'split-zi')}
    natal = nine_pillars_from_datetimes(dt, lon, birth['gender'], **options)
    timeline = []
    for point in points(request.get('observations', [])):
        fields(point, ('at',), ('longitude', 'meridian'))
        observed = instant(point['at'])
        flow = nine_pillars_from_datetimes(dt, lon, birth['gender'], observed,
                   angle(point.get('longitude', birth['longitude']), 'longitude'),
                   obs_tz_meridian_deg=meridian(point, observed), **options)
        timeline.append((point['at'], flow))
    return natal, timeline


def supplied_states(request):
    given = request['pillars']
    if isinstance(given, dict):
        fields(given, FOUR)
        given = [given[key] for key in FOUR]
    if not isinstance(given, list):
        raise ValueError('pillars 需要四柱对象或四柱、九槽数组')
    stage, padded = validate_and_normalize_pillars(given)
    natal = padded[:4]
    if stage:
        if 'samples' in request:
            raise ValueError('九柱数组已包含流盘，请只提供一种流盘输入')
        return natal, [(None, padded)]
    timeline = []
    for sample in points(request.get('samples', [])):
        fields(sample, ('at', 'pillars'))
        instant(sample['at'])
        flow = fields(sample['pillars'], FIVE)
        timeline.append((sample['at'], natal + [flow[key] for key in FIVE]))
    return natal, timeline


def inputs(request):
    if not isinstance(request, dict):
        raise ValueError('请求必须是 JSON 对象')
    schema = request.get('schema')
    if schema == LEGACY_WIRE:
        fields(request, ('schema', 'input_origin', 'pillars'), ('samples', 'locations'))
        if request['input_origin'] not in ('external_pillars', 'constructed_test'):
            raise ValueError('input_origin 不受支持')
        if not isinstance(request['pillars'], dict):
            raise ValueError('旧版客户端需要四柱对象')
        if request.get('locations') is not None:
            labels = fields(request['locations'], ('birth', 'current'))
            if not all(isinstance(label, str) for label in labels.values()):
                raise ValueError('locations 需要地点名称')
    elif schema == SCHEMA:
        common = ('input_origin', 'k', 'action_scope')
        if 'birth' in request:
            fields(request, ('schema', 'birth'), (*common, 'observations', 'zi_mode'))
        else:
            fields(request, ('schema', 'pillars'), (*common, 'samples'))
        if 'input_origin' in request and request['input_origin'] not in (
                'external_pillars', 'constructed_test', 'civil_datetime'):
            raise ValueError('input_origin 不受支持')
        if ('birth' in request and request.get('input_origin') == 'external_pillars'
                or 'pillars' in request and request.get('input_origin') == 'civil_datetime'):
            raise ValueError('input_origin 与实际输入模式不匹配')
    else:
        raise ValueError('不支持的请求版本')
    k = request.get('k', 5)
    if type(k) is not int or k < 1:
        raise ValueError('k 必须为正整数')
    scope = request.get('action_scope', 'all_32')
    if scope not in ('all_32', 'stems_20', 'branches_12'):
        raise ValueError('action_scope 不受支持')
    civil = 'birth' in request
    try:
        natal, timeline = calendar_states(request) if civil else supplied_states(request)
    except (OverflowError, OSError) as exc:
        raise ValueError('时刻超出此公历实现支持的范围') from exc
    for _, state in timeline:
        if validate_and_normalize_pillars(state)[0] == 0:
            raise ValueError('观察点必须提供流年、流月、流日、流时')
    return natal, timeline, k, scope


def score_text(value):
    """Round an exact ratio to 15 significant digits without decimalizing its large operands."""
    if not value:
        return '0'
    numerator = abs(value.numerator)
    denominator = value.denominator
    # Estimate the decimal scale from bit lengths, then check it with integers.
    # 0.30103 approximates log10(2); the estimate never decides rounding.
    magnitude = (numerator.bit_length() - denominator.bit_length()) * 30103 // 100000
    places = 16 - magnitude
    if places >= 0:
        numerator *= 10 ** places
    else:
        denominator *= 10 ** -places
    while numerator < denominator * 10**15:
        numerator *= 10
        places += 1
    digits, remainder = divmod(numerator, denominator)
    if remainder:
        # Keep at least one guard digit plus a sticky digit: exact halfway values
        # and values infinitesimally above them must round to different neighbors.
        digits = 10 * digits + 1
        places += 1
    else:
        # Match exact Decimal division's preferred exponent (e.g. "0.5" or "120").
        while places > 0 and digits % 10 == 0:
            digits //= 10
            places -= 1
    with localcontext() as ctx:
        ctx.prec = 15
        ctx.rounding = ROUND_HALF_EVEN
        signed_digits = -digits if value < 0 else digits
        return str(Decimal(signed_digits).scaleb(-places))


def display(value):
    """Round only the wire representation, after all exact ranking and tie tests."""
    if isinstance(value, Fraction):
        return score_text(value)
    if isinstance(value, dict):
        return {key: display(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [display(item) for item in value]
    return value


def reading(state, k, scope, sources):
    ranked = rank_all_32(state, k, scope)
    base = ranked['baseline']
    cell = base['day_stem'] + base['natal_month']
    chosen = [r['elements'] for r in ranked['directions'] if r['rank'] == 1 and r['pure'] and r['elements']]
    text = ('按本盘联合试算，首位五行方案为' + '或'.join('、'.join(group) for group in chosen)
            if chosen else '本盘没有通过逐项增益和真子集比较的非空五行方案')
    text += '。单动作首位为' + '、'.join(r['name'] for r in ranked['actions'] if r['rank'] == 1) + '。'
    evidence = sources.get(cell, {})
    citations = evidence.get('classical_citations', [])
    contexts = evidence.get('source_context', [])
    explanation = (f"{base['day_stem']}日{base['natal_month']}月按表 6.1 取"
                   f"{base['primary_god']}为尊、{base['secondary_god']}为佐。" + text)
    if citations:
        item = citations[0]
        explanation += f"尊佐取法可查《{item['title']}》{item['section']}（{item['passage_id']}）。"
    elif contexts:
        explanation += '所列章段供核对本月取法，具体尊佐顺序按工程规则表。'
    return {
        'method': ranked['rule_id'], 'algorithm_version': VERSION,
        'status': 'determined' if chosen else 'no_additional_need',
        'auxiliary': {'alternatives': [{'elements': group} for group in chosen]},
        'reason': text, 'explanation': explanation,
        'pillars': list(state), 'stage': validate_and_normalize_pillars(state)[0],
        'vector_210': encode_vector_210(state),
        'baseline': display(base), 'actions': display(ranked['actions']), 'directions': display(ranked['directions']),
        'evaluated': {'actions': 32, 'directions': 32}, 'action_scope': scope, 'k': k,
        'classical_citations': citations, 'diagnostic_citations': [],
        'source_context': contexts,
        'engineering_basis': [{'source': '算法规范 v2.1', 'sha256': SPEC_SHA, 'section': '表 6.1、6.2，第 7、8 章',
                               'day_stem': base['day_stem'], 'month_branch': base['natal_month']}],
        'evidence_status': ('verified_method_basis_attached' if citations else
                            'source_context_only' if contexts else 'specification_cell_only'),
    }


def calculate_rows(parsed, sources):
    natal, timeline, k, scope = parsed
    cache = {}

    def row_at(state):
        key = tuple(state)
        if key not in cache:
            cache[key] = reading(state, k, scope, sources)
        return cache[key]

    birth_row = row_at(natal)
    rows = [dict(row_at(state), at=at, supplied_time_pillars=dict(zip(FIVE, state[4:]))) for at, state in timeline]
    return birth_row, rows


def analyze(request, release, lock, metadata):
    try:
        parsed = inputs(request)
    except ValueError as exc:
        return {'status': 'invalid_input', 'reason': str(exc)}
    source_file = 'app/universal_sources.json'
    if source_file not in lock['files']:
        raise ValueError('missing universal source packet in release lock')
    sources = json.loads((release / source_file).read_text(encoding='utf-8'))['cells']
    birth_row, rows = calculate_rows(parsed, sources)
    return {
        'schema': 'bazi-evidence-chain-0.2', 'status': 'computed', 'engine_status': 'computed',
        'input_origin': request.get('input_origin', 'civil_datetime' if 'birth' in request else 'external_pillars'),
        'algorithm_version': VERSION, 'native_result': {'version': VERSION, 'pillars': dict(zip(FOUR, parsed[0]))},
        'natal': birth_row, 'timeline': rows, 'evidence_contexts': [],
        'chain_summary': {'computed_points': len(rows), 'determined_points': sum(row['status'] in ('determined', 'no_additional_need') for row in rows),
                          'points_with_verified_method_citations': sum(bool(row['classical_citations']) for row in rows),
                          'all_returned_conclusions_have_method_citations': all(row['classical_citations'] for row in [birth_row, *rows])},
        'provenance': {'algorithm_version': VERSION, 'specification_sha256': SPEC_SHA,
                       'source_packet_sha256': lock['files'][source_file], 'catalog_sha256': lock['catalog_sha256'],
                       'seed_sha256': lock['seed_sha256'], 'index_built_at': metadata['built_at'],
                       'ranking_arithmetic': 'exact_rational', 'wire_scores_significant_digits': 15},
        'boundaries': {'classical_citations_are_method_basis': True, 'classical_text_proves_engineering_coefficients': False,
                       'location_used_for_calendar': 'birth' in request, 'real_prediction_validated': False,
                       'calendar_authenticated': False, 'interval_inferred_between_samples': False},
    }
