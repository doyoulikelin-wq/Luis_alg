"""Bridge to the existing native evidence chain and the configured model. No client-selected hosts."""
import http.client
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import classics_search
import reading_context
import shape_knowledge
import feng_shui
import light_dialogue
from storage import Fault
import usage_meter
from advisory_prompts import (ROUTING, PERSONA, PROFESSIONAL, JSON_REPLY, TEXT_REPLY,
                              _LANGUAGE_DELIVERY, _NARRATIVE_READING)
from streaming import (chat_request, check_model_error, json_timeout, provider,
                       model_endpoint, model_error, model_http_error, model_key, open_upstream,
                       retry_before_output)

# The standalone llm example shares the production adapters in the same repository.
if Path(__file__).parent.name == 'llm':
    import sys
    sys.path.append(str(Path(__file__).resolve().parents[1] / 'server'))
import dao_context
import chart_questions
import advisory_days
from advisory_citations import CitedProse, quotation_to_verify, quote_options
from advisory_profile import birth_notice, missing_birth_fields, model_profile, profile_answer, require_birth


import advisory_context
import advisory_response
import advisory_routing
import reading_tools
from advisory_context import (
    BIRTH_DATE, _FOLLOW, calendar_context, calendar_targets, civil_period, instant, local_memory,
    month_progress, observation_label, observation_zone, other_observation_day, period_text, term_window,
)
from advisory_response import InvalidJSONAnswer, _SETUP_PATH, dedupe
from advisory_routing import (
    _BIRTH_REQUEST, _EXPLANATORY, _GX_BASIS, _GX_DETAIL, _GX_SCORE, _PERSONAL_RESULT, _SCOPES,
    direct_reading_question, personal_focus, ranking_request, reading_period, reading_scope,
    requested_flow_day, result_followup,
)

CLASSICS=json.loads(Path(__file__).with_name('classics.json').read_text())['entries']
BOOKS={entry['id']:entry for entry in CLASSICS}
UNKNOWN='出生时辰未填写，时柱未知。现有算核需要完整四柱，涉及时柱的判断和个人喜用暂时无法确定。'
MISSING='请先填写生辰资料并生成四柱，以便分析个人喜用。'


def private_file(env):
    name = os.environ.get(env)
    if not name:
        return ''
    try: return Path(name).read_text().strip()
    except (OSError, UnicodeError):return ''


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None


def remote(url, token, payload, timeout, upstream):
    if not token: raise Fault(503,upstream+'_unconfigured','服务尚未配置，请稍后再试。')
    req=urllib.request.Request(url,data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json'})
    try:
        with open_upstream(req,timeout) as res:
            return json.loads(res.read(16*1024*1024+1))
    except urllib.error.HTTPError as ex:
        if upstream == 'model':
            raise model_http_error(ex) from None
        ex.close()
        if upstream=='analysis' and ex.code in (400,422):raise Fault(422,'invalid_chart','现有算核无法接收这组四柱与流盘，请核对资料。') from None
        if ex.code==429: raise Fault(429,upstream+'_busy','服务正在处理其他请求，请稍后重试。') from None
        raise Fault(502,upstream+'_unavailable','上游服务暂时无法完成请求，请稍后重试。') from None
    except (ValueError, OSError, http.client.HTTPException) as error:
        if upstream == 'model':
            raise model_error('timeout' if isinstance(error, TimeoutError) else 'network') from None
        raise Fault(502,upstream+'_unavailable','服务暂时未返回有效结果，请稍后重试。') from None


def model_json(system, payload, purpose):
    # Only classifiers retry here. compose owns the answer contract and the
    # single recovery budget shared with its checked text writer.
    classifier = None
    if purpose == 'routing' and 'question' in payload and 'recent' in payload:
        classifier = 'dialogue' if 'catalog' in payload or 'reading_tools' in payload else 'photo'
    try:
        return _json_request(system, payload, purpose, classifier, repair=False)
    except Fault as error:
        if not classifier or getattr(error, 'model_issue', None) not in ('invalid_format', 'invalid_tool_call'):
            raise
    # Keep the same turn budget, provider, and unmodified user context. The bad
    # output is not an instruction, an answer, or part of the retry prompt.
    return _json_request(system, payload, purpose, classifier, repair=True)


@retry_before_output
def _json_request(system, payload, purpose, classifier, *, repair):
    key = model_key(purpose)
    reading = purpose == 'routing' and payload.get('reading_tools') is True and reading_tools.available()
    if 'reading_tools' in payload:
        payload = {k: v for k, v in payload.items() if k != 'reading_tools'}
    if repair:
        system += '\n本轮只分类。不要回答用户、调用工具或附加解释。仅返回一个符合要求的 JSON 对象。'
        if reading:
            system += '若需本人解读，把动作填入 reading_action（new、continue、apply、verify 或 schedule），其余填 null。'
    request = chat_request(system, payload, purpose)
    request['response_format'] = {'type': 'json_object'}
    if repair and provider() == 'openai':
        request['response_format'] = reading_tools.recovery_format(
            photo=classifier == 'photo', reading=reading, daily='asks_daily_fortune' in system)
    elif reading and not repair:
        reading_tools.offer(request)
    call = usage_meter.start_call(purpose, request['model'], request.get('reasoning_effort')) if key else None
    if repair and call is not None:
        call['format_retry'] = True
    try:
        raw = remote(model_endpoint(), key, request, json_timeout(purpose), 'model')
    except Fault as error:
        if getattr(error, 'model_issue', None) == 'refusal':
            usage_meter.record_issue(call, 'refusal')
        raise
    if isinstance(raw, dict):
        usage_meter.record_usage(call, raw.get('usage'))
    refused = check_model_error(raw) == 'refusal'
    if not refused and isinstance(raw, dict) and raw.get('error'):
        fault = Fault(502, 'model_response', '模型未返回完整答复，请重试。')
        fault.model_issue = 'upstream'
        raise fault
    finish = None
    issue = 'refusal' if refused else 'invalid_format'
    completed_answer = False
    try:
        choice = raw['choices'][0]
        finish = choice['finish_reason']
        if refused:
            raise ValueError('refusal')
        if finish == 'length':
            issue = 'truncated'
            raise ValueError('length')
        message = choice.get('message')
        if (finish in ('tool_calls', 'function_call') or message.get('tool_calls')
                or message.get('function_call') is not None):
            issue = 'invalid_tool_call'
            if 'tools' in request and finish == 'tool_calls' and len(raw['choices']) == 1 and isinstance(message, dict):
                return reading_tools.route(message)
            raise ValueError('unexpected tool call')
        if finish != 'stop':
            raise ValueError('incomplete model output')
        if purpose == 'answer':
            if len(raw['choices']) != 1:
                raise ValueError('ambiguous completion')
            # Only the content of a completed, non-tool message is repairable.
            # Missing or null content and JSON scalars belong to the same case.
            completed_answer = True
        content = message.get('content')
        result = json.loads(content) if isinstance(content, str) else content
        if completed_answer:
            # A refusal or tool request carried in structured content is not
            # an empty answer. Never echo it or try another output format.
            for part in result if isinstance(result, list) else (result,):
                if isinstance(part, dict):
                    if part.get('refusal') or part.get('type') == 'refusal':
                        issue = 'refusal'
                        raise ValueError('refusal')
                    if part.get('tool_calls') or part.get('function_call') is not None:
                        issue = 'invalid_tool_call'
                        raise ValueError('unexpected tool call')
        if not isinstance(content, str) or not isinstance(result, dict):
            raise ValueError('expected JSON object')
        if classifier:
            reading_tools.validate_route(result, photo=classifier == 'photo', reading=reading)
        return result
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        usage_meter.record_issue(call, issue, finish)
        failure = InvalidJSONAnswer if completed_answer and issue == 'invalid_format' else Fault
        fault = failure(502, 'model_response', '模型未返回完整答复，请重试。')
        fault.model_issue = issue
        raise fault from None


ELEMENTS = frozenset('金木水火土')
GX_VERSION = 'GX-120-TOPK-V2.1'
STEMS = frozenset('甲乙丙丁戊己庚辛壬癸')
_ACTION_NAME = re.compile(r'(?:[明藏][甲乙丙丁戊己庚辛壬癸]|支[子丑寅卯辰巳午未申酉戌亥])')
_WIRE_SCORE = re.compile(r'-?[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]+)?')


def ranked_rows(rows, score_key):
    """Preserve upstream competition ranks and decimal strings, including cutoff ties."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError('invalid ranking')
    result = []
    seen = set()
    previous_rank = 0
    for position, item in enumerate(rows, 1):
        rank, score = item['rank'], item[score_key]
        if (type(rank) is not int or rank < 1 or rank not in (previous_rank, position)
                or not isinstance(score, str) or len(score) > 80 or not _WIRE_SCORE.fullmatch(score)):
            raise ValueError('invalid rank or score')
        entry = {'rank': rank, score_key: score}
        if score_key == 'delta_J':
            key = item['name']
            if not isinstance(key, str) or not _ACTION_NAME.fullmatch(key):
                raise ValueError('invalid action')
            entry['name'] = key
        else:
            elements, pure = item['elements'], item['pure']
            if (type(pure) is not bool or not isinstance(elements, list) or len(elements) > 5
                    or not all(e in ELEMENTS for e in elements) or len(set(elements)) != len(elements)):
                raise ValueError('invalid direction')
            key = frozenset(elements)
            entry.update(elements=elements, pure=pure)
        if key in seen:
            raise ValueError('duplicate ranking entry')
        seen.add(key)
        result.append(entry)
        previous_rank = rank
    return result


def row_info(row, version=None, *, include_excerpts=False):
    status = row['status']
    uncertain = isinstance(status, str) and (status.startswith('undetermined') or status in ('indeterminate','not_determined'))
    if not uncertain and status not in ('determined','no_additional_need','outside_supported_domain','out_of_scope'):
        raise ValueError('unknown result status')
    groups = (row.get('auxiliary') or {}).get('alternatives', [])
    if not isinstance(groups,list) or (status == 'determined') != bool(groups):
        raise ValueError('inconsistent result alternatives')
    alternatives = []
    for group in groups:
        elements = group['elements']
        if not isinstance(elements,list) or not elements or not all(e in ELEMENTS for e in elements):
            raise ValueError('invalid set of elements')
        option = {'elements':elements}
        for key in ('primary','secondary'):
            values = group.get(key)
            values = [] if values is None else [values] if isinstance(values,str) else values
            if not isinstance(values,list) or any(e not in elements for e in values):
                raise ValueError('invalid priority')
            option[key] = values
        alternatives.append(option)
    citations = []
    if status in ('determined','no_additional_need'):
        citations = dedupe([{'book':x['title'],'chapter':x['section']} for x in row.get('classical_citations',[])
                            if x.get('title') and x.get('section') and x.get('claim_role') == 'method_basis'
                            and x.get('attached_to_confirmed_result') is True])
    result = {'status':status, 'explanation':row.get('explanation') or row.get('reason') or '', 'at':row.get('at'),
              'alternatives':alternatives, 'citations':citations}
    if include_excerpts and citations:
        # Only the chat model needs the verbatim source. The public chart contract
        # remains a book-and-chapter record for each applicable result.
        excerpts = {}
        for item in row.get('classical_citations', []):
            if item.get('claim_role') != 'method_basis' or item.get('attached_to_confirmed_result') is not True:
                continue
            passage = classics_search.verified_excerpt(item)
            if passage:
                excerpts.setdefault((passage['book'], passage['chapter']), passage)
        result['excerpts'] = excerpts
    if version == GX_VERSION or row.get('algorithm_version') == GX_VERSION:
        if row.get('algorithm_version') != GX_VERSION or (version is not None and version != GX_VERSION):
            raise ValueError('inconsistent GX version')
        if status not in ('determined','no_additional_need'):
            raise ValueError('invalid GX status')
        baseline = {key:row['baseline'][key] for key in ('primary_god','secondary_god')}
        if any(stem not in STEMS for stem in baseline.values()):
            raise ValueError('invalid GX baseline')
        actions = ranked_rows(row['actions'], 'delta_J')
        directions = ranked_rows(row['directions'], 'V')
        choices = [r['elements'] for r in directions if r['rank'] == 1 and r['pure'] and r['elements']]
        if [a['elements'] for a in alternatives] != choices:
            raise ValueError('GX direction winners disagree with alternatives')
        leaders = '、'.join(a['name'] for a in actions if a['rank'] == 1)
        result.update(algorithm_version=GX_VERSION, baseline=baseline, actions=actions, directions=directions,
                      explanation=reading_text(result)+'单动作首位为'+leaders+'。')
    return result


def analyze(profile, native, known=None, *, include_excerpts=False):
    if not profile or profile.get('hour_known') is not True or known is False or not native:
        unknown = bool(profile) and (profile.get('hour_known') is False or known is False)
        message = UNKNOWN if unknown else ('你的生辰资料已经保存。这次没有收到排盘结果，请刷新后再试。' if profile else MISSING)
        return {'status':'hour_unknown' if unknown else 'missing_input','message':message,'natal':None,'current':None,'citations':[]}
    if not isinstance(native,dict) or native.get('schema')!='core-yongshen-input-0.1' or native.get('input_origin')!='external_pillars' or not isinstance(native.get('samples'),list) or len(native['samples'])>1:
        raise Fault(422,'invalid_chart','四柱或流盘格式有误。')
    if profile.get('pillars') and native.get('pillars')!=profile['pillars']:
        raise Fault(409,'profile_changed','生辰与保存的档案不一致，请刷新。')
    upstream_input = native
    if native['samples']:
        sample = native['samples'][0]
        flow = sample.get('pillars') if isinstance(sample,dict) else None
        if not isinstance(flow,dict) or set(flow) != {'year','month','day','hour','luck'}:
            raise Fault(422,'invalid_chart','流盘需要流年、流月、流日、流时和大运栏位。')
        if flow['luck'] is None:
            if profile.get('gender') not in ('male','female'):
                raise Fault(422,'invalid_chart','排运性别未知，无法核对这个流盘。')
            # The old gateway shape insists that luck is a string. Only the new
            # pillars contract represents a pre-luck observation explicitly.
            upstream_input = {'schema':'gx-universal-input-2.1','input_origin':'external_pillars',
                              'pillars':native['pillars'],'samples':native['samples']}
    # The operator supplies the GX gateway. Chart requests cannot choose their own upstream.
    url = os.environ.get('GUIGUI_BLESSED_URL', '')
    endpoint = urlsplit(url)
    loopback_http = endpoint.scheme == 'http' and endpoint.hostname in ('127.0.0.1', 'localhost', '::1')
    if (not endpoint.hostname or endpoint.username or endpoint.password or endpoint.fragment
            or endpoint.query or not (endpoint.scheme == 'https' or loopback_http)):
        raise Fault(503, 'analysis_unconfigured', '算核连接配置有误。')
    token = private_file('GUIGUI_BLESSED_TOKEN')
    raw=remote(url,token,upstream_input,148,'analysis')
    try:
        if (raw.get('schema_version',raw.get('schema')) != 'bazi-evidence-chain-0.2'
                or raw.get('engine_status') != 'computed' or not raw.get('request_id')
                or not all(raw['native_result']['pillars'][k] == native['pillars'][k] for k in ('year','month','day','hour'))):
            raise ValueError('wrong chart or unaudited result')
        timeline = raw['timeline']
        if not isinstance(timeline,list) or len(timeline) != len(native['samples']):
            raise ValueError('wrong observation count')
        version = raw.get('algorithm_version') or raw['natal'].get('algorithm_version')
        if (isinstance(version,str) and version.startswith('GX-') and version != GX_VERSION
                or version == GX_VERSION and raw['native_result'].get('version',version) != version):
            raise ValueError('unrecognized or inconsistent GX version')
        natal = row_info(raw['natal'],version,include_excerpts=include_excerpts)
        current = None
        if timeline:
            expected = native['samples'][0]
            row = timeline[0]
            if (instant(row['at']) != instant(expected['at'])
                    or not all(row['supplied_time_pillars'][k] == expected['pillars'][k] for k in ('year','month','day','hour','luck'))):
                raise ValueError('wrong observation')
            current = row_info(row,version,include_excerpts=include_excerpts)
            if current.get('algorithm_version') != natal.get('algorithm_version'):
                raise ValueError('inconsistent result versions')
        sources=dedupe((current or {}).get('citations',[])+natal['citations'])
        return {'status':'ready','natal':natal,'current':current,'message':'' if current else '本次只有本命结果，未提供当前大运流盘。','citations':sources}
    except (AttributeError,KeyError,TypeError,IndexError,ValueError):raise Fault(502,'invalid_analysis','算核返回格式无法识别。') from None


_LANGUAGE_TAG = re.compile(r'[a-z]{2,3}(?:-[a-z]{3}){0,3}(?:-[a-z]{4})?(?:-[a-z]{2}|-[0-9]{3})?(?:-[a-z0-9]{5,8}|-[0-9][a-z0-9]{3})*(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*(?:-x(?:-[a-z0-9]{1,8})+)?', re.ASCII | re.I)


_GX_METHOD = ('单动作榜逐一试算32种明干、藏干和地支。delta_J 是加入一个动作相对原盘的效用变化。'
              '五行方向榜联合试算五行的32个子集，包括空集。V 是联合增益减去每个入选元素1/40的复杂度分。'
              '合格的非空组合要求每个元素单独有正增益，联合净增益高于每个真子集；这类组合优先排名。'
              '首位有效组合给出共同需要的元素，并列的组合各自可选。没有合格组合则无需新增五行。'
              '尊神和佐神按本命日干、月支查定。古籍只用于核对相应取法，分数和名次来自模型试算。')

_TERMS = {
    '四柱':'四柱就是出生年、月、日、时的四组干支。每组由一个天干和一个地支组成，合起来是八个字。',
    '八字':'出生年、月、日、时各用一组天干地支表示，合计八个字，也叫四柱。',
    '日主':'日主指日柱的天干，是传统八字里用来描述其他干支与命主关系的参照。',
    '五行':'五行是木、火、土、金、水这五类传统概念。',
    '流年':'流年指所讨论的那一年的干支。它和出生年份的年柱可以指不同的年份。',
    '大运':'大运是传统排盘中通常以十年为一段的运程，与一年一换的流年时间尺度不同。',
    '用神':'用神是传统命理分析命局时选取的关键作用。不同取法着眼点有别，不能简单理解成五行里缺哪一个就补哪一个。',
    '喜神':'喜神指在具体取法中能起辅助、配合作用的五行。',
    '时柱':'时柱是四柱中表示出生时辰的那组干支。',
}

# Use the same element cycle and polarity order as the chart, even without a book hit.
for _relation, (_same, _opposite) in zip(('与日主同五行', '日主所生', '日主所克', '克日主', '生日主'), reading_context._TEN_GODS):
    for _name, _polarity in ((_same, '相同'), (_opposite, '相反')):
        _TERMS[_name] = f'{_name}按天干相对日主的生克和阴阳来定，属{_relation}，与日主阴阳{_polarity}。'


_JOINT_GLOSS = ('共同入选说的是这张盘在这个时点的试算结果。每一项单独加入都有正增益，'
                '整组的联合净增益比只取其中任何一部分都高。'
                '主次只按结果中明确标出的主用和辅助来讲。合用时的用量比例不能从排名推出。')


def reading_text(row):
    status = row['status']
    if status == 'no_additional_need':
        return '现有组合无需额外补充五行。'
    if status != 'determined':
        reason = row['explanation']
        if status in ('outside_supported_domain','out_of_scope'):
            if '全链规则未接合' in reason:
                return '你的四柱已经齐了。目前能核对的方法还没覆盖这个组合，暂时无法确定喜用。'
            if '五层中出现' in reason:
                return '这个时段的大运和年月日时放在一起，还没有能核对的完整结论，暂时无法确定喜用。'
            return '你的四柱已经齐了。现有方法对这组条件还没有足够依据，暂时无法确定喜用。'
        else:
            if '未取得同口径裁决' in reason or '仍需整盘取用裁决' in reason:
                return '候选规则只能解释其中一部分条件，还不足以确定整个命盘的喜用。'
            return '你的四柱已经齐了，现有方法给出的线索还不够，暂时无法确定喜用。'
    choices = []
    for option in row['alternatives']:
        names = '、'.join(option['elements'])
        text = names+'共同需要' if len(option['elements']) > 1 else names
        priorities = []
        if option['primary']:
            priorities.append('主用'+'、'.join(option['primary']))
        if option['secondary']:
            priorities.append('辅助'+'、'.join(option['secondary']))
        if priorities:
            text += '（'+'，'.join(priorities)+'）'
        choices.append(text)
    return ('喜用为'+choices[0]+'。') if len(choices)==1 else ('可选方案分别为'+'，或'.join(choices)+'。每组是一个完整方案。')


def scoped_reading(scope, report, context, now, flow_hour=None):
    if scope == 'other_time':
        return '这次没有为你指定的日期或时段排盘，无法给出那个时段的喜用。', []
    parts, cited = [], []
    if scope in ('natal','compare'):
        parts.append('按你的本命四柱，'+reading_text(report['natal']))
        cited.extend(report['natal']['citations'])
    if scope in ('current','today','compare','full_day'):
        row = report['current']
        if row is None:
            parts.append('目前只有本命结果。缺少这个观测时点的大运流盘，暂时无法确定此刻喜用。')
        else:
            label, problem = observation_label(row['at'],context,now,today=scope in ('today','full_day'),flow_hour=flow_hour)
            if problem:
                parts.append(problem)
            else:
                parts.append('按'+label+'的流盘，'+reading_text(row))
                cited.extend(row['citations'])
                if context is None and scope in ('current','compare'):
                    parts.append('这个结果只对应上面列出的时点。')
        if scope in ('today','full_day'):
            parts.append('全天各时段尚未逐一核算。')
    return '\n'.join(parts), dedupe(cited)


@retry_before_output
def limited_reply(data, on_delta):
    return advisory_response.limited_reply(data, on_delta, compose=compose)


@retry_before_output
def compose(data, sources, on_delta, on_progress=None):
    return advisory_response.compose(data, sources, on_delta, on_progress, model_json=model_json)


def narrative_facts(profile, native, observation, focuses, routes, question, recent, now, report=None):
    return advisory_context.narrative_facts(
        profile, native, observation, focuses, routes, question, recent, now, report,
        analyze=analyze, clock=datetime.now,
    )


def _reading_evidence(data, state, prior, action, *, favorable=False):
    if state is None:
        return
    facts = data.get('chart_reading', {})
    if facts.get('status') != 'ready' and not favorable:
        return
    focus = data['reading_focus']
    periods = facts.get('periods', {})
    verified = [key for key in focus if (
        (key == 'chart' and facts.get('natal')) or (key == 'favorable' and favorable)
        or periods.get(key, {}).get('status') in ('ready', 'before_first_luck'))]
    state['current'] = {'focus':focus, 'verified':verified}
    # Only the computed calendar can name a target. A verified year and a
    # month in that same year identify one window, not two alternatives.
    targets = {periods[key]['requested_period'] for key in verified
               if key in ('year', 'month') and periods[key].get('requested_period')}
    if targets and not any(period.get('status') == 'comparison' for period in periods.values()):
        target = max(targets, key=len)
        if (all(target.startswith(label) for label in targets)
                and re.fullmatch(r'[12]\d{3}年(?:(?:1[0-2]|[1-9])月)?', target)):
            state['current']['period_target'] = target
    if prior:
        data.update(prior_reading=prior, reading_action=action)
        data['instruction'] += (' 按 prior_reading 的原问题和本轮补充接着答。旧答仅作语境，不是核实依据。'
                                '要求细化就说明优先选择及可小步验证的条件，不劝孤注一掷。'
                                '只有实际核对发现具体矛盾时才更正，不能凭空撤回上次建议。')
        if not prior['summary']:
            data['instruction'] += ' 上次的时间范围已失效，只承接话题，按本次时点重新核对。'
    if prior or set(focus) & {'luck', 'year'}:
        data['instruction'] += (' 本轮核实的范围为 ' + ('、'.join(verified) or '仅已知本命') +
                                '。上轮范围与本次分开，未取得的时段不能说成未排或用户没填。')


def chart_answer(question, memory, profile, native, observation, focus, routes, terms,
                 on_delta, *, recent, clock, calendar_now, on_progress=None, report=None, favorable_limit=None,
                 period_question=None, daily_fortune=None, on_reading=None, reading_state=None, prior=None):
    target = period_question or question
    if prior and prior['summary'] and not (period_question or advisory_routing.mentions_period(question)):
        target = prior.get('period_target', prior['question'])
    facts = narrative_facts(profile,native,observation,focus,routes,target,recent,clock,report)
    sources = {}
    instructions = _NARRATIVE_READING
    if routes.get('selected_chart'):
        instructions += (' 这是测试者主动选定的命盘，解读对象可能是第三人，用提问中的称呼。'
                         '以本轮选中的命盘为准，不能从历史回复或聊天里的另一个人取盘，不要要求重发已有的干支。')
    if set(focus) & {'day','hour'}:
        instructions += (' 针对今日运势，从 periods.day 的流日干支及它与原局的关系切入；'
                         '问此刻时看 periods.hour。observation 是该时点核对过的流盘，natal 是出生盘。'
                         '只问今天的日柱或干支，就直接报该柱。'
                         '只提用得上的背景，别把流时推成一整天，也别拿眼下的柱代替另一天或另一个时辰。'
                         '对方追问资料是否不足时，按这一轮实际拿到的字段纠正先前误说；'
                         '如果某层没有核实，就点明这一层，不要推断用户漏填或编造上轮为何失败。')
    if period_question is not None:
        instructions += (' 这轮是在核对日柱，直接告诉对方查到的干支。问资料够不够就直接回答；问怎么排就简述按历法连续纪日的取法。'
                         '别猜界面、设置或网络哪里出错。用户没有让你重报生日、性别、出生地或本命四柱，也没有让你重做整段解读。用一两句自然的话答完。')
    if facts['status'] == 'ready':
        instructions += (' 当前会话的本命干支以 chart_reading.natal.pillars 为准，即使此前回复曾说缺盘，'
                         '这轮也直接用已经核实的柱位解读。婚恋问题可从日支（夫妻宫）与命局的关系谈起。'
                         '涉及男女不同取法时按本轮已填的排运性别读，直接讲适用的一种。'
                         '仅在所问内容确实依赖缺少的资料时点明限制，婚姻现状以用户自述为准。')
    if favorable_limit:
        instructions += ' 对所问个人喜用，可核对的范围是：'+favorable_limit
    if routes.get('setup_requested') is True:
        instructions += ' 用户明确询问资料操作时可告知入口「'+_SETUP_PATH+'」。'
    pillars = (profile or {}).get('pillars') or {}
    explicit_source = bool(_GX_BASIS.search(question) or '《' in question)
    if explicit_source or (terms and routes.get('consult_classics') is True):
        candidate = quotation_to_verify(question)
        sources = (classics_search.exact_matches(candidate,question,birth_pillars=pillars) if candidate
                   else classics_search.retrieve(question,terms=terms,limit=3 if explicit_source else 2,birth_pillars=pillars))
    data = {'question':question,'memory':memory,'route':'personal','reading_focus':focus,
            'chart_reading':facts,'calendar_now':calendar_now,'profile_saved':bool(profile),'saved_profile':model_profile(profile),
            'evidence':sources,'instruction':instructions}
    if daily_fortune:
        data['daily_fortune'] = daily_fortune
    dao_context.attach(data)
    if 'day' in focus and 'day' not in facts.get('unavailable_periods',[]) and not facts.get('observation'):
        # The public calendar needs a clock and zone, not a user's birthday.
        if not other_observation_day(period_question or question,clock):
            from shape_context import civil_pillars
            data['calendar_now']['day'] = civil_pillars(clock)['day']
            data['instruction'] += (' calendar_now 是该时区当下按历法核定的日柱，可直接回答今天的干支，'
                                    '与本人原局或已校验的五层观测分开。没有设备时区时明说按北京时间。')
    if on_reading and facts['status'] == 'ready' and period_question is None:
        on_delta = on_reading()
    if period_question is None:
        _reading_evidence(data, reading_state, prior, routes.get('reading_action'))
    return compose(data,sources,on_delta,on_progress)


def _theory_answer(question, memory, nearby, profile, calendar_now, routes, knowledge_terms, on_delta, on_progress,
                   on_reading=None, *, original_question):
    if on_reading and question == original_question:
        comparison = chart_questions.stem_comparison(question)
        if comparison:
            emit = on_reading(local=True)
            if emit:
                emit(comparison)
            return comparison, []
    sources, public, instructions = {}, {}, ''
    ids = routes.get('ids')
    catalog_ids = [i for i in ids[:4] if isinstance(i,str) and i in BOOKS] if isinstance(ids,list) else []
    gx_method = _GX_DETAIL.search(question) or (
        _FOLLOW.search(question) and any(_GX_DETAIL.search(r['content']) for r in nearby[-2:]))
    if gx_method:
        public['gx_method'] = _GX_METHOD
        instructions = '用户询问双榜的通用方法。用 gx_method 解释所问部分；排名和分数属于现代试算。'
    candidate = quotation_to_verify(question)
    if candidate:
        sources = classics_search.exact_matches(candidate, question)
        if not sources:
            titles = re.findall(r'《[^《》]{1,50}》',question)
            if titles:
                named = '或'.join(dict.fromkeys(titles))
                message = '现有典籍录文中，我没查到这句话出自'+named+'的记录，目前无法给它标出篇章。'
            else:
                message = '现有典籍录文中，我没查到这句话，目前无法给它标出书名和篇章。'
            if on_delta:
                on_delta(message)
            return message,[]
    elif not gx_method or _GX_BASIS.search(question):
        sources = classics_search.retrieve(question, terms=knowledge_terms, preferred_ids=catalog_ids)
        if not classics_search.database_available():
            # An offline catalog can support a paraphrase, never an exact quotation.
            titles = [classics_search.norm(t) for t in re.findall(r'《([^《》]+)》',question)]
            for key in catalog_ids:
                book = classics_search.norm(BOOKS[key]['book'])
                if not titles or any(t in book for t in titles):
                    sources.setdefault(key, BOOKS[key])
    if not gx_method:
        definitions = [meaning for term,meaning in _TERMS.items() if term in question or term in knowledge_terms]
        if definitions:
            public['definitions'] = definitions
        if not sources:
            if definitions:
                instructions = '根据 native.definitions 先给出实际区分依据，再解释生活类比及其局限。关于更具体的断语和古文，现有资料不足以核对。'
            elif 'month' in calendar_now:
                instructions = '历法部分直接按 calendar_now 答，不必要求生辰或引文。其他说法缺少可核对的篇章，不编造原文或个人断语。'
            else:
                instructions = '本轮没有找到直接支持所问说法的篇章。结合问题说明还不能据此核实哪一层；不能给出未经核对的特定命理规则、个人断语、书章或原话。'
        else:
            instructions = '问术语区别先按 native.definitions 核对定义。围绕问题从 evidence 选择相符的篇章、条件及例外。原句与解释相互对应。追问承接近邻对话，但以本轮 evidence 核对依据。'
    data = dict(question=original_question, memory=memory, calendar_now=calendar_now, evidence=sources,
                native=public, instruction=instructions, route='theory', profile_saved=bool(profile))
    if on_reading and (public or sources or 'month' in calendar_now):
        on_delta = on_reading(theory=True)
    return compose(data, sources, on_delta, on_progress)


@dataclass(frozen=True, kw_only=True)
class _PersonalReading:
    """Keep one turn's chosen question, profile and observation together across GX calls."""
    question: str
    original_question: str
    resumed: bool
    memory: dict
    nearby: list
    profile: dict | None
    native: dict | None
    observation: dict | None
    routes: dict
    clock: datetime
    calendar_now: dict
    knowledge_terms: list
    card: dict | None
    on_delta: Callable | None
    on_progress: Callable | None
    on_reading: Callable | None = None
    reading_state: dict | None = None
    prior: dict | None = None

    def answer(self, intent):
        if self.on_progress and self.profile and self.profile.get('pillars'):
            self.on_progress('chart')
        focus = (['favorable'] if intent.followup == 'basis'
                 else personal_focus(self.question, self.routes, self.nearby))
        if 'favorable' not in focus:
            return self._chart(focus, period_question=intent.period_question)
        now = datetime.now(timezone.utc)
        proposed = self.routes.get('reading_scope')
        scope = reading_scope(self.question, proposed, self.observation, now)
        period = reading_period(self.question, proposed, self.observation, now)
        if len(focus) > 1 and proposed in _SCOPES:
            # A year under discussion need not be the time of a separate favorable-elements question.
            scope = period = proposed
        if period == 'other_time':
            limit = scoped_reading(period, None, self.observation, now)
            if len(focus) > 1:
                return self._chart(focus, favorable_limit=limit[0])
            return limit
        report = analyze(self.profile, self.native, include_excerpts=True)
        if report['status'] != 'ready':
            if len(focus) > 1 or self.card:
                return self._chart(focus, report=report, favorable_limit=report['message'])
            return self._limited_answer(scope, report)
        return self._explain_report(focus, report, scope, period)

    def _chart(self, focus, *, report=None, favorable_limit=None, period_question=None):
        return chart_answer(
            self.question, self.memory, self.profile, self.native, self.observation, focus,
            self.routes, self.knowledge_terms, self.on_delta, recent=self.nearby, clock=self.clock,
            on_reading=self.on_reading, reading_state=self.reading_state, prior=self.prior,
            calendar_now=self.calendar_now, on_progress=self.on_progress, daily_fortune=self.card,
            report=report, favorable_limit=favorable_limit, period_question=period_question,
        )

    def _limited_answer(self, scope, report):
        previous_assistant = [r['content'] for r in self.nearby if r['role']=='assistant']
        already_mentioned = any(_BIRTH_REQUEST.search(t) or '还没有可核对的命盘' in t or '还没有你的生辰' in t for t in previous_assistant)
        # A personal question may also have a useful everyday or limited answer.
        prior_reading = any(r['role']=='user' and _PERSONAL_RESULT.search(r['content']) and not _EXPLANATORY.search(r['content']) for r in self.nearby)
        discussed = already_mentioned or prior_reading
        show_help = not self.resumed and self.routes.get('setup_requested') is True
        limit_state = 'missing_profile' if not self.profile else ('hour_unknown' if report['status']=='hour_unknown' else 'saved_no_chart')
        data={'question':self.original_question,'memory':self.memory,'route':'personal','evidence':{},
              'profile_saved':bool(self.profile),'saved_profile':model_profile(self.profile),
              'calendar_now':self.calendar_now,'chart_limit':limit_state,'reading_scope':scope,'same_limit_discussed':discussed,
              'allow_setup_help':show_help}
        if limit_state=='missing_profile':
            fact='当前账号没有保存任何出生档案，也没有任何已核实的命盘内容。只能据此说眼下定不了他的个人喜用。不要声称已经知道任何出生事实。'
        elif limit_state=='hour_unknown':
            data['known_pillars']=self.profile.get('pillars') or {}
            fact='档案已保存，时柱未知。只能用 known_pillars 里真实存在的干支，不能确定完整个人喜用。'
        else:
            fact='档案已保存，这次没有相应的排盘结果，暂时不能判断喜用。不要暗示用户漏填。'
        data['instruction']=fact+' 回应用户眼下的问题，不索取资料。只有 allow_setup_help 为真才可说设置入口。'
        if show_help:
            data['instruction']+=' 生辰资料入口为「'+_SETUP_PATH+'」。'
        if scope:
            data['max_sentences']=2
            data['instruction']+=' 只答当前可核实的范围，最多两句短句、总计约45个汉字。没有用户原话佐证，不得说“你之前问过”等。不要讲术语、其它占法、性格、生活建议。'
            repeat = discussed and not self.resumed and not self.profile
            if repeat and not show_help:
                data['brief_repeat']=True
                data['max_sentences']=1
                data['instruction']+=' 对方换了问法。只用一句直接说明换到所问时点也仍不能判断。不要再提原因、前置条件或以前的聊天。'
        if self.resumed:
            data['resuming_question']=self.question
        if self.on_progress:
            self.on_progress('composing')
        return limited_reply(data,self.on_delta)

    def _explain_report(self, focus, report, scope, period):
        sources, public, confirmed = {}, {}, ''
        # Recheck after the upstream request. A temporal cutover can occur while it is running.
        now = datetime.now(timezone.utc)
        flow_hour = self.native['samples'][0]['pillars'].get('hour') if self.native['samples'] else None
        sections = ('natal','current')
        if (scope or period) in ('current','today','full_day'):
            sections = ('current',)
        elif (scope or period) == 'natal':
            sections = ('natal',)
        if scope:
            confirmed, original_citations = scoped_reading(scope,report,self.observation,now,flow_hour)
            # Modern reports contain the mechanism and comparison data that can
            # explain this result. Legacy and unavailable observations stay factual.
            if any((report.get(side) or {}).get('algorithm_version') != GX_VERSION for side in sections):
                return confirmed, original_citations
            if 'current' in sections:
                _, problem = observation_label(report['current']['at'],self.observation,now,
                                               today=scope in ('today','full_day'),flow_hour=flow_hour)
                if problem:
                    return confirmed, original_citations
        if sections == ('current',) and not report['current']:
            return report['message'] or '本次没有当前流盘，暂时不能按这个时点分析。', []
        ranking = ranking_request(self.question)
        for section in sections:
            row=report.get(section)
            if not row:continue
            if section == 'current':
                label, problem = observation_label(row['at'],self.observation,now,today=period in ('today','full_day'),flow_hour=flow_hour)
                if problem:
                    if sections == ('current',): return problem, []
                    continue
            public[section]={k:row[k] for k in ('at','status','alternatives','algorithm_version','baseline','actions','directions') if k in row}
            if section=='current':
                public[section]['observed_at']=label
            if ranking:
                boards, first_only, want_scores = ranking
                point = {k:public[section][k] for k in ('at','observed_at','algorithm_version') if k in public[section]}
                for board in boards:
                    fields = ('rank','name') if board == 'actions' else ('rank','elements','pure')
                    if want_scores:
                        fields += ('delta_J',) if board == 'actions' else ('V',)
                    point[board] = [{k:entry[k] for k in fields} for entry in row.get(board,[])
                                    if not first_only or entry['rank']==1]
                public[section]=point
                continue
            if not _GX_SCORE.search(self.question):
                for board, score in (('actions','delta_J'),('directions','V')):
                    if board in public[section]:
                        public[section][board] = [
                            {k:v for k,v in entry.items() if k != score} for entry in public[section][board]]
            public[section]['explanation']=reading_text(row)
            keys=[]
            for idx,source in enumerate(row['citations']):
                key=f'{section}_{idx}'
                sources[key]=row.get('excerpts',{}).get((source['book'],source['chapter']),source)
                keys.append(key)
            public[section]['source_ids']=keys
        instructions='针对个人八字。仅用 native 中与问题对应的本命或当前结果。未提供所问时点的结果时说明缺失，不以本命代替。每个观测点只代表该时点，不推断全天或其他日期。若无法确定，说明原因。问传统取法时先说其中的作用和条件；只在对方问到榜单时列相应名次，问到分数时才报数值。'
        if ranking:
            instructions+=' 只回答所问榜单和名次，包括并列。没有所问数据时直接说明。不要补报其他候选、章节或未要求的分数。被问到分数时，delta_J 在正文称「增益」，V 称「净增益」。'
        elif any('actions' in section for section in public.values()):
            instructions+=' actions 是逐一加入一种干支动作后的排名，delta_J 为相对原盘的增益。directions 是五行组合的联合试算排名，V 为扣除组合复杂度的净增益。保留算核的名次及并列；只有 alternatives 中入选的整组是喜用。只答被问到的榜及对应时点，不把单动作、尊神或佐神当作五行喜用。baseline 中的尊神和佐神是日干月支的取法；典籍只支持这个取法，具体分数与排名由算核给出。只有正文用到该取法才选它的 source_ids。问到共同入选时，只解释所问的区别。' + _JOINT_GLOSS
        else:
            instructions+=' 把实际使用结果的 source_ids 原样列出。'
        named_work = bool(re.search(r'《[^《》]+》',self.question)) or any(
            title in classics_search.norm(self.question) for title in classics_search.BOOK_NAMES)
        asks_general = named_work
        if asks_general and not ranking:
            candidate = quotation_to_verify(self.question)
            if candidate:
                general = classics_search.exact_matches(candidate, self.question, birth_pillars=(self.profile or {}).get('pillars') or {})
                instructions += (' 所问原句已在这次的 general 条目中查到。' if general else
                                 ' 指名那句话未在所问书籍的现有录文中找到；明确说无法核对，不用其他章节替它作证。')
            else:
                general = classics_search.retrieve(self.question, terms=self.knowledge_terms, limit=3, birth_pillars=(self.profile or {}).get('pillars') or {})
            instructions += ' 对额外询问的经典通则另行解释。只有明确比较别的日主时才用该对照片段，标明它仅属于另盘；通则与对照均不为本人的试算结果作证。'
            for key,source in general.items():
                if not any((v['book'],v['chapter'])==(source['book'],source['chapter']) for v in sources.values()):
                    sources[key] = dict(source, use='仅作本轮通则释义，不支持个人结论')
        if confirmed:
            instructions += ' 下方 verified_result 给出这次查得的范围。保留其中的有效时点、组合、并列与限制，用符合当前对话的自己的话完整作答。不要照抄字段文本、重复前次开场或列无关榜单。'
        data = dict(question=self.question, memory=self.memory, calendar_now=self.calendar_now, evidence=sources,
                    native=public, instruction=instructions, route='personal', profile_saved=bool(self.profile))
        if self.card:
            data['daily_fortune'] = self.card
        data['saved_profile'] = model_profile(self.profile)
        data['birth_hour_known']=bool(self.profile and self.profile.get('hour_known'))
        if self.profile and self.profile.get('pillars'):data['birth_pillars']=self.profile['pillars']
        data['reading_focus'] = focus
        if len(focus)>1:
            data['chart_reading'] = narrative_facts(self.profile,self.native,self.observation,focus,self.routes,self.question,self.nearby,self.clock,report)
            data['instruction'] += _NARRATIVE_READING
            dao_context.attach(data)
        _reading_evidence(data, self.reading_state, self.prior, self.routes.get('reading_action'),
                          favorable=bool(public))
        delta = self.on_reading() if self.on_reading else self.on_delta
        if not confirmed:
            return compose(data,sources,delta,self.on_progress)
        # Make the verified facts available to the writer. Sending the preformatted
        # chart summary as a delta used to force the same first sentence every turn.
        data['verified_result'] = confirmed
        published = False
        def forward(part):
            nonlocal published
            published = True
            delta(part)
        try:
            return compose(data,sources,forward if delta else None, self.on_progress)
        except Fault as error:
            if (published or not error.code.startswith('model_')
                    or getattr(error, 'model_issue', None) in ('refusal', 'truncated')):
                raise
            if delta:
                delta(confirmed)
            return confirmed,[]


def answer(question, memory, profile, native, lookup=None, observation_context=None, on_delta=None, on_progress=None,
           *, username=None, daily_fortune=None, missing_birth=(), test_chart=None, on_reading=None, calendar_zone=None,
           on_mode=None, previous_mode=None, ordinary=False, companion=None, same_pair_profile=None, reading_state=None,
           dietary_preferences=None):
    def mark_reading():
        if on_mode and (on_progress or on_reading):
            on_mode('tianji')

    def reading_delta():
        mark_reading()
        return on_reading() if on_reading else on_delta

    device_zone = observation_zone(observation_context) or observation_zone(daily_fortune)
    clock = datetime.now(device_zone or ZoneInfo('Asia/Shanghai'))
    memory = local_memory(memory,clock.tzinfo)
    recent = memory.get('current_thread',[])
    if 'archive' in memory:
        recent = [r for r in memory['archive'] if r['is_current']]
    calendar_now = {'at':clock.isoformat(), 'timezone':clock.tzinfo.key, 'date':clock.date().isoformat(),
                    'timezone_basis':'device_observation' if device_zone else 'beijing_fallback'}
    if reading_state and reading_state.get('current_only'):
        calendar_now.update(advisory_context.calendar_basis(question, (), clock))
        # No semantic decision may widen a source restriction or turn a
        # calendar mention into a request to look up an account reading.
        if on_mode:
            on_mode('renli')
        return _chat_answer(question, {'current_thread': []}, None, calendar_now, {}, (), False,
                            on_delta, on_progress, renli=True,
                            guidance='只根据用户本条消息明确提供的材料回答，不调用或推测历史对话、个人档案、记忆或命盘。'
                                     '直接完成当前任务，缺少必要信息时只问本题需要的内容。')
    original_question = question
    guest = bool(reading_state and reading_state.get('guest'))
    if guest:
        # Only the conversation since the handover belongs to this speaker.
        # Omitted turns must not reopen the owner's older context.
        start = next((i for i in range(len(recent)-1, -1, -1) if recent[i]['role'] == 'user'
                      and advisory_routing.speaker_change(recent[i]['content']) == 'guest'), len(recent))
        recent = [] if advisory_routing.speaker_change(question) else recent[start:]
        memory = {'current_thread': recent}
        companion = dietary_preferences = daily_fortune = None
        profile = native = username = None
    nearby = advisory_routing.task_window(question, recent, 12)
    # Use the same civil date for routing and early answers as the reading tools.
    calendar_now.update(advisory_context.calendar_basis(question, nearby, clock, calendar_zone))
    card_time = instant(daily_fortune['observed_at']) if daily_fortune else None
    question, resumed, acknowledgement = advisory_routing.resume_question(question, recent, previous_mode=previous_mode)
    if acknowledgement and not recent:
        if on_mode:
            on_mode('renli')
        return ('你保存的资料我看到了。' if profile else '收到。我的档案里目前还没有保存记录。'), []
    if daily_fortune and on_mode and on_reading and not (resumed or nearby or test_chart):
        readback = advisory_routing.card_readback(question, daily_fortune)
        if readback:
            emit = on_reading(local=True)
            if emit:
                emit(readback)
            return readback, []
    app = bool(on_mode and on_reading)
    excluded = dao_context.pair_excludes_account(question, nearby)
    active = feng_shui.active_request(question)
    owner = (advisory_routing.resolve_reading_owner(question, nearby, guest=(reading_state or {}).get('guest'))
             if app and not test_chart else None)
    barrier = owner.barrier if owner else None
    paused = app and not test_chart and advisory_routing.pauses_reading(active)
    if paused:
        ordinary = True
    if paused or barrier == 'other':
        # A switch can deliberately suppress prior binding. Limit the router
        # and the writer even when the preceding profile lookup had no anchor.
        start = advisory_routing.visible_reading((reading_state or {}).get('prior'), recent)
        nearby = advisory_routing.other_reading_window(nearby, recent[start] if start is not None else None)
        memory = {'current_thread': nearby}
    allow_tool = app and not (test_chart or ordinary or barrier or excluded or
                              advisory_routing.ordinary_request(active) or advisory_routing.ongoing_translation(
                                  question, (r['content'] for r in reversed(nearby) if r['role'] == 'user')))
    prior = None
    if allow_tool and reading_state and not (resumed or missing_birth):
        prior = advisory_routing.reading_anchor(question, reading_state.get('prior'), recent)
    practical = app and not (test_chart or resumed) and advisory_routing.practical_task(
        active, meal=bool(reading_state and reading_state.get('meal_topic')), prior=prior)
    if practical:
        allow_tool, prior = False, None
    routes, factual, text_task = advisory_routing.classify(
        question, nearby, profile, calendar_now, daily_fortune, card_time, resumed=resumed,
        test_chart=test_chart, missing_birth=missing_birth, model_json=model_json, catalog=CLASSICS,
        previous_mode=previous_mode,
        app=app, reading_tools=allow_tool, prior=prior, owner=owner,
    )

    # A semantic veto applies before lookup, memory expansion and every local
    # fallback. It can narrow the local decision, never authorize a reading.
    if owner and routes.get('account_context', 'normal') != 'normal':
        on_mode('renli')
        window = [] if routes['account_context'] == 'guest' else advisory_routing.other_reading_window(nearby)
        return _chat_answer(question, {'current_thread': window}, None, calendar_now, routes, (), text_task,
                            on_delta, on_progress, renli=True,
                            guidance='只用本轮对话中明确给出的信息，不代入账号资料。能直接回答就回答，确需分清对象时只问一句。')

    if owner and text_task:
        # The writer needs the material, not the account or earlier readbacks.
        profile = None
        memory = {'current_thread': advisory_routing.other_reading_window(nearby)}

    withheld_chat_profile = False
    if not text_task and (excluded or barrier == 'other'):
        # A data restriction alone does not ask for a third-party reading.
        withheld_chat_profile = excluded and routes.get('route') == 'chat' and not routes.get('chart_request')
        routes = dict(routes, chart_request='other')
        # Keep the existing whole-question terminology fallback while excluding the profile.
        if withheld_chat_profile and advisory_routing._TERM_QUESTION.fullmatch(question.strip()):
            routes['route'] = 'theory'

    def recalled_memory():
        terms = routes.get('memory_terms')
        if (lookup and not paused and barrier != 'other' and not excluded and routes.get('chart_request') != 'other'
                and 'archive' not in memory and isinstance(terms, list)):
            expanded = [term for term in terms[:6] if isinstance(term, str) and 1 < len(term) <= 16]
            if expanded:
                return local_memory(lookup(question + ' ' + ' '.join(expanded)), clock.tzinfo)
        return memory

    task = (advisory_routing.active_task(feng_shui.active_request(question), routes.get('route'))
            if on_mode and not text_task else question)
    if task != question:
        ordinary = advisory_routing.ordinary_request(task)
    if practical or (on_mode and advisory_routing.everyday_basis(task, previous_mode)):
        ordinary = True
    if ordinary and not text_task and (natal_request := dao_context.pasted_natal_request(question)):
        ordinary = advisory_routing.ordinary_request(natal_request)
    if (allow_tool and not (text_task or ordinary or resumed or routes.get('delivery_language'))
            and routes.get('chart_request') != 'other' and routes.get('route') in ('personal', 'chat', 'profile', 'theory')
            and not dao_context.pasted_natal_request(task)):
        checked = reading_tools.lookup(task, routes, prior, profile, clock, nearby)
        if checked:
            text, calculated = checked
            on_mode('tianji' if calculated else 'renli')
            if calculated and reading_state is not None:
                reading_state['current'] = {'focus':['luck'], 'verified':['luck']}
            emit = on_reading(local=True) if calculated else on_delta
            if emit:
                emit(text)
            return text, []
    continuation = None
    if app and not (text_task or ordinary or resumed or test_chart) and routes.get('route') in ('chat','personal'):
        if barrier == 'ordinary':
            ordinary = True
        elif barrier == 'other':
            routes = dict(routes, chart_request='other')
            if re.search(r'看|算|分析|解读', task) and (advisory_routing._READING_TOPICS.search(task) or '工作运' in task):
                routes['route'] = 'personal'
        elif barrier == 'theory':
            routes = {'route':'theory'}
        elif allow_tool and routes.get('chart_request') != 'other':
            routes, continuation = advisory_routing.reading_plan(task, routes, prior, previous_mode)
    personal_lookup = allow_tool and routes.get('route') == 'personal' and routes.get('chart_request') == 'self'
    personal_tool = personal_lookup and (continuation or routes.get('reading_action') == 'new')
    pair_topic = None
    if on_mode and on_reading and not (test_chart or text_task or ordinary or resumed
                                      or dao_context._GROUP.search(question)):
        pair_topic = advisory_routing.pair_question(task, nearby, previous_mode)
        if pair_topic == 'method':
            mark_reading()
            return compose(dict(question=question, route='theory', calendar_now=calendar_now,
                                memory={'current_thread': nearby}, evidence={}, native={},
                                instruction='直接回答合盘方法能判断什么、哪些无法确认。只用已经明确的资料，'
                                            '估填时辰一律当未知，不代填、不倒推。不从命盘推断对方动机或关系结局。'
                                            '不要求先交两人资料，不代入账户档案。'), {}, on_reading(local=True), on_progress)
    guidance = ''
    if on_mode and not (personal_tool or resumed or test_chart or text_task or routes.get('setup_requested') or routes.get('route') == 'profile'):
        # Decide the requested method before inspecting the availability of a chart.
        if light_dialogue.incident(task):
            guidance = light_dialogue.INCIDENT
        elif not ordinary and advisory_routing.asks_personal_reading(task):
            if routes.get('chart_request') != 'other' and routes.get('route') == 'chat':
                routes = dict(routes, route='personal', chart_request='self')
        elif (routes.get('route') in ('chat', 'personal') and light_dialogue.life_choice(task)
              and not (advisory_routing._READING_TOPICS.search(task) or _GX_DETAIL.search(task)
                       or (previous_mode == 'tianji' and advisory_routing.continues_topic(task)))):
            guidance = light_dialogue.CHOICE
    if on_mode and (guidance or ordinary or text_task or (not personal_tool and previous_mode == 'renli' and advisory_routing.continues_topic(question))):
        # A correction must precede local calendar/reading fallbacks and missing-profile prompts.
        on_mode('renli')
        if not text_task:
            memory = recalled_memory()
        return _chat_answer(question, memory, profile, calendar_now, routes, missing_birth, text_task,
                            on_delta, on_progress, renli=True, companion=companion, guidance=guidance,
                            dietary_preferences=dietary_preferences)
    # A dated lookup is independent of the homepage card, live GX sample and
    # the classifier's estimate of which calendar layers are available.
    if (not text_task and routes.get('chart_request') != 'other' and not routes.get('delivery_language')
            and test_chart != 'different' and not dao_context.DECLINE_CHART.search(question)):
        day_clock = clock.astimezone(calendar_zone) if calendar_zone else clock
        text = None if missing_birth else chart_questions.relative_day_answer(task, profile, day_clock)
        if not text:
            focus = routes.get('reading_focus')
            classified = routes.get('route') == 'personal' and isinstance(focus, list) and 'day' in focus
            dated = advisory_days.resolve(task, nearby, day_clock, classified=classified,
                                          personal_window=personal_lookup)
            if dated:
                mark_reading()
                text = advisory_days.answer(
                    question, dated, None if missing_birth else profile, compose=compose,
                    on_progress=on_progress, stream=on_delta is not None,
                    missing_notice=birth_notice(missing_birth) if missing_birth else '')
        if text:
            delta = on_reading(local=True) if on_reading else on_delta
            if delta:
                delta(text)
            return text, []
    if not text_task:
        if routes.get('route') == 'feng_shui' and not feng_shui.excluded(question):
            return feng_shui.Request(), []
        if routes.get('route') == 'feng_shui' or (on_mode and '风水' in question and feng_shui.excluded(question)):
            # A refusal is authoritative even when the semantic router followed
            # the previous topic. Retain an explicit request for one's own chart.
            if routes.get('route') == 'feng_shui':
                routes = dict(routes, route='chat')
            if routes.get('chart_request') != 'other' and re.search(
                    r'(?:^|[，,。！!；;]|风水)\s*(?:我?只(?:想|要)?(?:问|看|按)?|我想问|请问)'
                    r'(?:我的)?(?:八字|本命)?(?:说)?(?:我喜什么五行|喜用|用神)', question):
                routes.update(route='personal', chart_request='self', reading_focus=['favorable'])
        calendar_now = {**calendar_now, **calendar_context(question,nearby,clock)}
        pair = dao_context.comparison(task, nearby, profile, same_profile=same_pair_profile)
        if pair is None and pair_topic == 'compare':
            pair = dao_context._ASK_PAIR
        if isinstance(pair, str):
            mark_reading()
            if on_delta:
                on_delta(pair)
            return pair, []
        if pair:
            mark_reading()
            delta = on_reading(pair=True) if on_reading else on_delta
            opening = pair['day_comparison'] + '\n\n'
            if delta:
                delta(opening)
            body, refs = compose({'question': question, 'route': 'personal', 'memory': {}, 'evidence': {},
                                  'pair_reading': pair, 'calendar_now':calendar_now, 'instruction': dao_context.PAIR_GUIDE}, {},
                                 delta, on_progress)
            return opening + body, refs
    if test_chart and not text_task and routes.get('route') != 'theory':
        routes, question = advisory_routing.select_chart(question, nearby, routes, test_chart)
        if routes is None:
            return question, []
        task = question
    route=routes.get('route')
    subject = routes.get('chart_request')
    card = None
    if (daily_fortune and routes.get('asks_daily_fortune') is True and not text_task and subject != 'other'
            and not advisory_days.other_date_mentioned(question) and not other_observation_day(question, card_time)):
        card = dict(daily_fortune, scope='personal' if profile else 'general')
        if not (routes.get('checks_flow_day') is True or
                re.search(r'干支|流[年月日时盘]|本命|原局|命盘|八字|四柱|大运|日[柱主干支]|十神|五行|喜用', question)):
            return compose({'question': question, 'route': 'chat', 'daily_fortune': card, 'calendar_now':calendar_now,
                            'memory': {'current_thread': nearby}}, {}, reading_delta(), on_progress)
        route, subject = 'personal', 'self'
        observation_context = observation_context or {'timezone': card['timezone']}
    intent = advisory_routing.reading_intent(
        task, nearby, routes, route, subject, text_task, factual, observation_context,
    )
    if intent.mechanism is not None:
        return shape_knowledge.MechanismRequest(intent.mechanism), []
    route, routes = intent.route, intent.routes
    if intent.followup == 'meaning':
        # The phrase is defined by the application's joint trial, not by any
        # text written about a particular day master or by a new chart fetch.
        data = {'question':question,'memory':memory,'route':'theory','evidence':{},
                'calendar_now':calendar_now,'native':{'joint_reading':_JOINT_GLOSS},
                'instruction':'对用户引用的上句作白话释义，直接解释一组五行合看的含义。不要重报命盘或套古籍类比。若用户问这句话的出处，说明这是应用联合比较的表达。'
                              '“共同”表示作为一组参与比较，单独也可能有作用。不要说缺一不可、比例相等、'
                              '必须在现实里补什么；没有明示主次就保留。不必提资料或检索状况。'}
        return compose(data,{},reading_delta(),on_progress)
    if (not text_task and subject != 'other' and test_chart != 'different'
            and not routes.get('delivery_language') and not missing_birth):
        direct = (chart_questions.direct_answer(task,profile)
                  or chart_questions.annual_group_answer(task,profile,clock)
                  or chart_questions.current_month_answer(task,profile,clock))
        if direct:
            delta = on_reading(local=True) if on_reading else on_delta
            if delta:
                delta(direct)
            return direct,[]
        if profile and ((route == 'profile' and chart_questions.is_derived(task))
                        or (route in ('theory','chat') and chart_questions.personal_claim(task))):
            route = 'personal'
            routes = dict(routes,route=route,chart_request='self')
    if missing_birth:
        if (intent.day_lookup and subject != 'self'
                and not re.search(r'我的|本人|本命|命盘|八字|运势|运气|财运|事业运|感情运',question)):
            # A public calendar lookup requires only an observation zone.
            return chart_answer(question,memory,None,None,observation_context,['day'],routes,[],on_delta,
                                recent=nearby,clock=clock,calendar_now=calendar_now,on_progress=on_progress,period_question=intent.period_question)
        fields = routes.get('fields') if isinstance(routes.get('fields'),list) else []
        asks_chart = route=='profile' and ('pillars' in fields or 'day_master' in fields or re.search(r'日主|日元|日干',task))
        if route=='personal' or asks_chart:
            mark_reading()
            notice = birth_notice(missing_birth)
            if routes.get('setup_requested') is True:
                notice += '可以到「'+_SETUP_PATH+'」补充。'
            if on_delta:
                on_delta(notice)
            return notice,[]
    if route=='profile':
        fields = routes.get('fields') if isinstance(routes.get('fields'), list) else []
        if on_mode and not (any(k in ('pillars','day_master','all') for k in fields)
                            or re.search(r'时辰|四柱|日主|日干|日元',task)):
            on_mode('renli')
        return profile_answer(profile,fields,task,username),[]
    memory = recalled_memory()
    proposed_terms = routes.get('knowledge_terms')
    knowledge_terms = [t.strip() for t in proposed_terms[:6] if isinstance(t,str) and 1 < len(t.strip()) <= 32] if isinstance(proposed_terms,list) else []
    if route in ('theory', 'personal'):
        mark_reading()
    if route == 'theory':
        return _theory_answer(task, memory, nearby, profile, calendar_now, routes, knowledge_terms,
                              on_delta, on_progress, on_reading, original_question=question)
    if route == 'personal':
        return _PersonalReading(
            question=question, original_question=original_question, resumed=resumed,
            memory=memory, nearby=nearby, profile=profile, native=native, observation=observation_context,
            routes=routes, clock=clock, calendar_now=calendar_now, knowledge_terms=knowledge_terms,
            card=card, on_delta=on_delta, on_progress=on_progress, on_reading=on_reading,
            reading_state=reading_state if app and not (excluded or test_chart or barrier) else None,
            prior=continuation,
        ).answer(intent)
    renli = False
    if on_mode:
        other_route = routes.get('route') if subject == 'other' and not withheld_chat_profile else None
        mode = advisory_routing.chat_mode(question, previous_mode, other_route=other_route)
        on_mode(mode)
        renli = mode == 'renli'
    return _chat_answer(question, memory, profile, calendar_now, routes, missing_birth, text_task,
                        on_delta, on_progress, renli=renli, companion=companion,
                        dietary_preferences=dietary_preferences)


def _chat_answer(question, memory, profile, calendar_now, routes, missing_birth, text_task,
                 on_delta, on_progress, *, renli, companion=None, guidance='', dietary_preferences=None):
    subject = routes.get('chart_request')
    data = dict(question=question, memory=memory, calendar_now=calendar_now, evidence={}, native={},
                instruction=guidance, route='chat', profile_saved=bool(profile))
    if renli:
        data['answer_mode'] = 'renli'
    if not text_task and not guidance and subject != 'other':
        data['saved_profile'] = model_profile(profile)
    if text_task:
        data['text_task'] = True
    if missing_birth and not renli and not text_task and subject != 'other':
        data['instruction'] = ('当前生辰未确认的项目为' + '、'.join(missing_birth) +
                               '。不要从旧聊天补齐排盘。只有在询问个人命盘或运势时说明相关缺项，其他话题正常回答。')
    language=routes.get('delivery_language')
    if (isinstance(language,str) and len(language)<=63 and _LANGUAGE_TAG.fullmatch(language)
            and language.split('-')[0].lower() not in ('und','mul','zxx')):
        data['delivery_language']=language
    data['setup_requested']=routes.get('setup_requested') is True
    if data['setup_requested']:
        data['setup_path']=_SETUP_PATH
    if dietary_preferences and not language and not data['setup_requested']:
        if diet := dietary_preferences(subject, routes.get('meal_for')):
            data['dietary_preferences'] = diet
    # Only the ordinary writer needs these choices, not the router, a reading,
    # captions or quoted dialogue. Keep raw user input out of system messages.
    if (companion and renli and not text_task and subject != 'other'
            and not language and not data['setup_requested'] and not advisory_routing.GREETING.fullmatch(question)):
        preferences = companion(calendar_now['date'])
        if preferences:
            data['companion_preferences'] = preferences
    return compose(data, {}, on_delta, on_progress)
