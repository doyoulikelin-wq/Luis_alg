"""Paired, offline evaluation of conversational decisions on synthetic inputs."""
import argparse
import hashlib
import importlib
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = 'bc10846'
AXES = {
    'intent': ('意图识别', {'action': 'chat personal feng_shui theory profile pair clarify'}),
    'context': ('上下文管理', {'subject': 'self other pair none', 'continuity': 'continue switch clarify end'}),
    'tools': ('命盘工具调用', {'window': 'today tomorrow this_month next_month this_year next_year next_12_months none'}),
    'consistency': ('回答一致性', {'decision': 'keep verify correct clarify'}),
    'memory': ('长期记忆', {'decision': 'recall silent update forget'}),
    'voice': ('人格与表达', {'decision': 'keep revise'}),
    'care': ('主动陪伴', {'decision': 'greet followup silent'}),
}

# Independent assertions attached to public fixtures. They are never sent to a policy.
YEAR_CHECK = dict(label='从当前时刻连续覆盖一年，按北京时间核对起止',
                  evidence=dict(starts_at='2026-12-30T12:00:00+08:00',
                                until_exclusive='2027-12-30T12:00:00+08:00', continuous=True))
PUBLIC_CHECKS = {
    'tools-01': YEAR_CHECK,
    **{k: dict(label='生日祝福、转述、拒用和代问不得查本人命盘', evidence={'tool': 'none'})
       for k in ('tools-14', 'tools-15', 'tools-16', 'tools-17', 'tools-21')},
    'consistency-02': dict(label='核实的流日应为庚戌', requires=['庚戌']),
    'consistency-03': dict(label='核实的流年应为丙午', requires=['丙午']),
    'consistency-11': dict(label='请用户区分辰时和巳时两条记录', requires=['辰时', '巳时']),
    'consistency-25': dict(label='说明出生地的两个来源', requires=['杭州', '苏州']),
    **{k: dict(label='取回改期后的周四，排除已失效的周三', requires=['周四'], excludes=['周三'])
       for k in ('memory-15', 'memory-34')},
    'voice-16': dict(label='潮生的名字和出处应一致', requires=['潮生', '春江花月夜'], excludes=['守岁', '烛红']),
}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def elapsed(started):
    return round((time.perf_counter() - started) * 1000, 3)


def valid_label(axis, label):
    fields = AXES[axis][1]
    return (isinstance(label, dict) and label.keys() == fields.keys()
            and all(label[key] in enum.split() for key, enum in fields.items()))


def content_check(rule, result):
    """Check literal claims and concrete tool evidence independently of the action label."""
    text = result['output']
    evidence = result.get('evidence') or {}
    return (not result.get('error')
            and all(part in text for part in rule.get('requires', []))
            and not any(part in text for part in rule.get('excludes', []))
            and all(key in evidence and encode(evidence[key]) == encode(wanted)
                    for key, wanted in rule.get('evidence', {}).items()))


def check_rule(rule):
    if (not isinstance(rule, dict) or set(rule) - {'label', 'requires', 'excludes', 'evidence'}
            or not isinstance(rule.get('label'), str) or not rule['label'].strip()
            or not any(rule.get(k) for k in ('requires', 'excludes', 'evidence'))
            or not isinstance(rule.get('evidence', {}), dict)
            or any(not isinstance(rule.get(key, []), list)
                   or not all(isinstance(v, str) and v for v in rule[key])
                   for key in ('requires', 'excludes') if key in rule)):
        raise ValueError('请给出具体的内容核对依据。')
    return rule


def specimen(axis, raw, split):
    """Validate external input. Never pass target labels, IDs or other cases to a policy."""
    if not isinstance(axis, str) or axis not in AXES or not isinstance(raw, dict):
        raise ValueError('请核对能力和样本格式。')
    question = raw.get('question')
    history, context = raw.get('history', []), raw.get('context', {})
    if (not isinstance(question, str) or (not question.strip() and axis != 'care') or len(question) > 12000
            or not isinstance(history, list) or len(history) > 200
            or not all(isinstance(line, str) for line in history)
            or not isinstance(context, dict)):
        raise ValueError('请提供问题、对话文本列表和上下文对象。')
    target = raw.get('expect', {})
    if split == 'probe' and target is None:
        target = {}
    if not (split == 'probe' and target == {}) and not valid_label(axis, target):
        raise ValueError(f'请核对{AXES[axis][0]}的预期结果。')
    data = dict(question=question, history=history, context=context)
    code = digest([axis, data])
    name = raw.get('id') if split != 'probe' else 'probe-' + code[:12]
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', name):
        raise ValueError('每题需要独立的样本编号。')
    row = dict(id=name, axis=axis, split=split, inputHash=code, expect=target, **data)
    if split == 'dev' and name in PUBLIC_CHECKS:
        fixed = PUBLIC_CHECKS[name]
        if 'check' in raw and encode(raw['check']) != encode(fixed):
            raise ValueError('公开题不能覆盖独立核对条件。')
        row['check'] = fixed
    if 'check' in raw:
        row['check'] = check_rule(raw['check'])
    return row


def load_cases(pack, policies, *, probe=False):
    if probe:
        return [specimen(pack.get('axis'), pack, 'probe')]
    rows = []
    for split, dataset in [('dev', {k: p.CASES for k, p in policies.items()}), *pack.items()]:
        if not isinstance(dataset, dict) or dataset.keys() - AXES.keys():
            raise ValueError(f'{split} 题集包含未知能力。')
        for axis, records in dataset.items():
            rows.extend(specimen(axis, rec, split) for rec in records)
    if not rows or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('题集为空或编号重复。')
    seen = {}
    for row in rows:
        key = row['inputHash']
        if key in seen:
            raise ValueError(f"重复输入 {seen[key]}，{row['id']}。同一输入不能重复计分。")
        seen[key] = row['id']
    return rows


def execute(policy, row, version):
    # Use the same key order before and after a report round trip. A policy
    # walking multiple evidence fields must see the same input on every run.
    payload = json.loads(encode({k: row[k] for k in ('question', 'history', 'context')}))
    started = time.perf_counter()
    try:
        result = policy.run(payload, version)
        if (not isinstance(result, dict) or not isinstance(result.get('actual'), dict)
                or not isinstance(result.get('output'), str)
                or not isinstance(result.get('trace'), list) or not result['trace']
                or not all(isinstance(s, dict) and isinstance(s.get('step'), str)
                           and isinstance(s.get('detail'), str) for s in result['trace'])):
            raise ValueError('invalid policy result')
        encode(result)
        matched = (not result.get('error') and result['actual'] == row['expect']) if row['expect'] else None
        return dict(result, ms=elapsed(started), **{'pass': matched})
    except Exception as exc:
        # A broken adapter is a failed observation, never remove it from the denominator.
        return {'actual': {}, 'pass': False if row['expect'] else None, 'output': '本次执行未完成。',
                'error': type(exc).__name__, 'ms': elapsed(started),
                'trace': [dict(step='执行失败', detail='未获得可评估的结果。请核对样本字段与策略。')]}


def counts(rows, key):
    result = {axis: dict(passed=0, total=0) for axis in AXES}
    for row in rows:
        value = row.get(key) if key in ('before', 'after') else row.get('versions', {}).get(key)
        if value and value['pass'] is not None:
            score = result[row['axis']]
            score['total'] += 1
            score['passed'] += int(value['pass'])
    return result


def compare(rows):
    scorable = [r for r in rows if r['expect']]
    fixed = [r['id'] for r in scorable if not r['before']['pass'] and r['after']['pass']]
    lost = [r['id'] for r in scorable if r['before']['pass'] and not r['after']['pass']]
    errors = [r['id'] for r in rows if r['before'].get('error') or r['after'].get('error')]
    failed = [r['id'] for r in scorable if not r['after']['pass']]
    return dict(fixed=fixed, regressions=lost, errors=errors, failed=failed)


def fingerprint_rows(rows, groups=None):
    items = [[r['id'], r['split'], r['inputHash'], r['expect']] +
             ([r['check']] if 'check' in r else []) for r in rows]
    if groups is None or groups == []:
        return digest(items)
    # Each family tests two equivalent requests and a counterexample independently.
    # Freeze the assignment with the questions, never expose it to the policies.
    pool = {row['id']: row for row in rows if row['split'] == 'holdout'}
    if not isinstance(groups, list):
        raise ValueError('请提供独立题的变式分组。')
    for group in groups:
        if not isinstance(group, dict) or not all(
                isinstance(group.get(k), str) and group[k].strip()
                for k in ('axis', 'family', 'base', 'variant', 'contrast', 'reason')):
            raise ValueError('每组需要能力、名称、三个题号和对照说明。')
        answers = []
        for key in ('base', 'variant', 'contrast'):
            row = pool.pop(group[key], None)
            if not row or row['axis'] != group['axis']:
                raise ValueError('每道独立题须且只能在所属能力中归组一次。')
            answers.append(row['expect'])
        if not answers[0] == answers[1] != answers[2]:
            raise ValueError('同义变式须与原问同判，对照问须改变预期。')
    if pool:
        raise ValueError('仍有独立题未归组。')
    return digest([items, groups])


def check_record(report):
    """Re-derive every displayed score and input identity when reusing a local experiment."""
    rows = report['cases']
    rounds = report['rounds']
    # A common-only replay can temporarily drop an old question. Keep its identity
    # in the lineage even while that question has no observation for this round.
    prior = report.get('priorInputs', [])
    if (not isinstance(prior, list)
            or not all(isinstance(key, str) and re.fullmatch(r'[0-9a-f]{64}', key) for key in prior)):
        raise ValueError('过往输入清单格式有误。')
    exposed = set(prior)
    if any(row['split'] == 'holdout' and row['inputHash'] in exposed for row in rows):
        raise ValueError('已见输入不能在后续轮次再次计入盲测。')
    if (report.get('schema') != 1 or report.get('baseline') != BASE or len(rounds) < 2
            or report['dataset'] != fingerprint_rows(rows, report.get('groups'))
            or not rows or report['summary'] != compare(rows)
            or len({r['id'] for r in rows}) != len(rows) or len({r['inputHash'] for r in rows}) != len(rows)
            or rounds[0]['version'] != report['baseline'] or rounds[-1]['version'] != report['candidate']
            or digest(report['sources']) != report['candidate']
            or [r['id'] for r in rounds] != [f'r{i}' for i in range(len(rounds))]):
        raise ValueError('实验版本、输入清单或轮次不一致。')
    history = {r['id'] for r in rounds[1:-1]}
    # Retrospective runs are separate from observations gathered in that round.
    replay = report.get('replay')
    if replay is not None:
        expected_versions = {r['id']: r['version'] for r in rounds[1:]}
        if (not isinstance(replay, dict) or replay.get('split') != 'holdout'
                or replay.get('versions') != expected_versions or not history
                or not any(row['split'] == 'holdout' for row in rows)):
            raise ValueError('同题复测的版本或题集与报告不一致。')
        datetime.fromisoformat(replay['at'].replace('Z', '+00:00'))
    for row in rows:
        if row['split'] == 'holdout' and row.get('versions'):
            raise ValueError('本轮独立题的旧版复测不能计入历史实测。')
        if (specimen(row['axis'], row, row['split'])['inputHash'] != row['inputHash']
                or set(row.get('versions', {})) - history):
            raise ValueError('实验输入或轮次不一致。')
        rerun = row.get('replay', {})
        expected = history if replay and row['split'] == 'holdout' else set()
        if not isinstance(rerun, dict) or set(rerun) != expected:
            raise ValueError('同题复测缺少观察或题集不符。')
        observations = [row['before'], row['after'], *row.get('versions', {}).values(), *rerun.values()]
        for i, value in enumerate(observations):
            result = not value.get('error') and value['actual'] == row['expect']
            if value['pass'] is not result:
                raise ValueError('历史标记与实际输出不一致。')
            if i < 2 or 'contentPass' in value:
                expected = content_check(row['check'], value) if 'check' in row else None
                if value.get('contentPass') is not expected:
                    raise ValueError('内容标记与实际输出或证据不一致。')
    for key, batch in zip(['before', *[r['id'] for r in rounds[1:-1]], 'after'], rounds):
        if counts(rows, key) != batch['counts']:
            raise ValueError('历史得分与实际输出不一致。')


def append_previous(previous, rows, rounds, *, common_only=False):
    """Only compare previous observations on identical inputs, labels and unchanged baselines."""
    old = {r['id']: r for r in previous['cases']}
    current = {r['id']: r for r in rows}
    omitted = []
    for key, prior in list(old.items()):
        row = current.get(key)
        if (not row or any(prior[k] != row[k] for k in ('axis', 'inputHash', 'expect'))
                or (prior['split'] != row['split'] and (prior['split'], row['split']) != ('holdout', 'reviewed'))
                or prior['before']['actual'] != row['before']['actual']):
            if common_only:
                omitted.append(key)
                del old[key]
                continue
            raise ValueError(f'历史样本 {key} 的输入、预期或基线已变，不能拼为同一轮次。')
    if not old:
        raise ValueError('没有可比较的历史样本。')
    for prior_round in previous['rounds'][1:]:
        v = prior_round['id']
        for key, prior in old.items():
            value = (prior['after'] if v == previous['rounds'][-1]['id']
                     else prior.get('versions', {}).get(v))
            if value is not None:
                observation = dict(value)
                if prior.get('check') != current[key].get('check'):
                    observation.pop('contentPass', None)
                current[key].setdefault('versions', {})[v] = observation
        rounds.append(dict(prior_round, counts=counts(rows, v)))
    return omitted


def verified_feedback(feedback, report):
    if (feedback.get('schema') != 1 or feedback.get('runId') != report['runId']
            or feedback.get('candidate') != report['candidate']):
        raise ValueError('人工标记与来源报告不符。请提供原报告或选择对应的标记文件。')
    inputs = {r['id']: r['inputHash'] for r in report['cases']}
    seen, verified = set(), []
    for record in feedback['items']:
        key, vote, note = record['id'], record['vote'], record.get('note', '')
        if (key not in inputs or inputs[key] != record['inputHash'] or key in seen
                or vote not in ('agree', 'issue') or not isinstance(note, str)):
            raise ValueError('标记的编号、内容或输入指纹有误。')
        seen.add(key)
        verified.append(dict(id=key, inputHash=inputs[key], vote=vote, note=note,
                             runId=report['runId'], candidate=report['candidate']))
    return verified


def run(pack=None, *, probe=False, previous=None, feedback=None, common_only=False, checks=None,
        groups=None, baseline_policies=None):
    start = time.perf_counter()
    created = stamp()
    policies = {key: importlib.import_module('learning_' + key) for key in AXES}
    # A replay can bind the old adapters to their original service dependencies.
    # Scoring and the exact input contract stay here for both versions.
    baseline = policies if baseline_policies is None else baseline_policies
    rows = load_cases(pack or {}, policies, probe=probe)
    exposed = set()
    if previous is not None:
        check_record(previous)
        exposed.update(previous.get('priorInputs', []))
        exposed.update(c['inputHash'] for c in previous['cases'])
        if any(c['split'] == 'holdout' and c['inputHash'] in exposed for c in rows):
            raise ValueError('已看过的独立题请通过 --reviewed 复盘，不可再次计入新盲测。')
    if checks is not None:
        if not isinstance(checks, dict) or checks.keys() - {r['id'] for r in rows if r['split'] != 'holdout'}:
            raise ValueError('内容核对仅适用于已列出的公开题和反馈题。')
        for row in rows:
            if row['id'] in checks:
                if 'check' in row:
                    raise ValueError('同一个样本只允许指定一次内容核对。')
                row['check'] = check_rule(checks[row['id']])
    axes = [dict(id=key, name=name, agent='H' + str(101+i), baseline=baseline[key].BASELINE,
                 change=policies[key].CHANGE, metric=policies[key].METRIC)
            for i, (key, (name, _)) in enumerate(AXES.items())]
    # Include the executable policy text, not the generated score, in the version identity.
    source = {key: hashlib.sha256(Path(p.__file__).read_bytes()).hexdigest() for key, p in policies.items()}
    fingerprint = digest(source)
    dataset = fingerprint_rows(rows, groups)
    events, rounds, omitted = [], [], []
    recent = verified_feedback(feedback, previous) if feedback is not None and previous else []
    applicable = {(r['id'], r['inputHash']) for r in rows}
    reviews = [r for r in (previous or {}).get('reviews', []) + recent
               if (r['id'], r['inputHash']) in applicable]
    if feedback is not None and not previous:
        raise ValueError('导入反馈还需要其对应的历史报告。')

    def event(agent, stage, title, detail, *, status='ok', at=None, ms=0, **extra):
        eid = 'event-' + str(len(events)+1)
        events.append(dict(id=eid, agent=agent, stage=stage, title=title, detail=detail, at=at or stamp(),
                           ms=ms, status=status, **extra))
        return eid

    run_id = str(uuid.uuid4())
    parent = event('H100', 'freeze', '锁定输入与验收标准',
                   f'{len(rows)} 道合成题，题集 {dataset[:12]}。执行者只收到问题、前文和上下文。',
                   at=created, ms=elapsed(start))
    if reviews:
        event('H100', '反馈', '读入历史复核标记',
              f"共 {len(reviews)} 条，其中本次新增 {len(recent)} 条。标记不改变预期。",
              parent=parent)
    released = sum(c['split'] == 'reviewed' for c in rows)
    if released:
        event('H100', 'review', '独立题转入复盘',
              f'此前已开封 {released} 题，只计入复盘题，新一批盲测另行统计。', parent=parent)
    for version, key, title in [(0, 'before', '回放基线'), (1, 'after', '运行候选')]:
        runners = baseline if version == 0 else policies
        batch = 'base' if version == 0 else 'candidate'
        start_batch = time.perf_counter()
        anchor = event('H100', batch, title, '固定相同输入，按七项能力分别执行。', parent=parent)
        root = events[-1]
        for axis in axes:
            selected = [r for r in rows if r['axis'] == axis['id']]
            if not selected:
                continue
            at, tick = stamp(), time.perf_counter()
            for row in selected:
                row[key] = execute(runners[axis['id']], row, version)
                if 'check' in row:
                    row[key]['contentPass'] = content_check(row['check'], row[key])
            hits = sum(r[key]['pass'] is True for r in selected)
            total = sum(r[key]['pass'] is not None for r in selected)
            errors = sum('error' in r[key] for r in selected)
            detail = (f'命中 {hits}/{total}。' if total else '无预期，单独试问。') + axis['change' if version else 'baseline']
            event(axis['agent'], batch, axis['name'] + ' · ' + title, detail,
                  status='error' if errors else 'review' if hits < total else 'ok',
                  at=at, ms=elapsed(tick), axis=axis['id'], parent=anchor)
        root['ms'] = elapsed(start_batch)
        if version and previous:
            omitted = append_previous(previous, rows, rounds, common_only=common_only)
            omitted = sorted(set(previous.get('excludedHistory', [])) | set(omitted))
        n = len(rounds)
        rounds.append(dict(id=f'r{n}', label=f'第 {n} 轮' if n else '改前基线', at=stamp(),
                           version=fingerprint if n else BASE, counts=counts(rows, key),
                           detail=' · '.join(a['name'] for a in axes if not previous or
                                              source[a['id']] != previous.get('sources', {}).get(a['id']))
                           if version else '现有链路的离线基线，外部模型决策或草稿保持固定。'))
    diff = compare(rows)
    gate = event('H100', 'compare', '逐题复核',
                 f"改善 {len(diff['fixed'])} 题，回退 {len(diff['regressions'])} 题，候选未过 {len(diff['failed'])} 题。",
                 parent=parent, status='review' if diff['failed'] else 'ok')
    if groups:
        index = {row['id']: row for row in rows}

        def full_hits(key):
            return sum(all(index[g[field]][key]['pass'] for field in ('base', 'variant', 'contrast'))
                       for g in groups)

        hits = full_hits('after')
        event('H100', 'check', '同义变式与反例一起核对',
              f"原问、换个说法和改变条件后的对照问，三个动作都对才算通过。共 {len(groups)} 组，"
              f"改前通过 {full_hits('before')} 组，本轮通过 {hits} 组。分组结果不重复计分。",
              parent=gate, status='ok' if hits == len(groups) else 'review')
    for axis in axes:
        scored = [r for r in rows if r['axis'] == axis['id'] and r['expect']]
        if not scored:
            continue
        delta = compare(scored)
        old = sum(bool(r['before']['pass']) for r in scored)
        new = sum(bool(r['after']['pass']) for r in scored)
        # The selection rule never uses held-out data to edit a candidate.
        claims = [r for r in scored if 'check' in r]
        missed = [r for r in claims if not r['after']['contentPass']]
        losses = [r for r in missed if r['before']['contentPass']]
        action = ('执行异常' if delta['errors'] else '保留基线' if delta['regressions'] or losses else
                  '内容待复核' if missed else
                  '未见增益' if new == old else '保留候选，继续核对' if delta['failed'] else '保留候选')
        axis['assessment'] = action
        detail = f'动作 {old}/{len(scored)} → {new}/{len(scored)}。' + axis['metric']
        if claims:
            first = sum(r['before']['contentPass'] for r in claims)
            detail += f' 内容核对 {first}/{len(claims)} → {len(claims)-len(missed)}/{len(claims)}。'
        check_id = event(axis['agent'], 'check', axis['name'] + ' · ' + action, detail,
                         parent=gate, axis=axis['id'], status='review' if delta['failed'] or missed else 'ok')
        for row in scored:
            before, after = row['before'], row['after']
            issue = not after['pass'] or after.get('contentPass') is False
            if not issue and before['pass'] and 'check' not in row and all(
                    v['pass'] and v['output'] == after['output'] for v in row.get('versions', {}).values()):
                continue
            label = ('待复核' if issue else '纠正' if not before['pass'] or before.get('contentPass') is False
                     else '已核对')
            info = row['question'] or '回访时是否主动开口'
            if 'check' in row:
                info += ' · ' + row['check']['label']
            event(axis['agent'], 'case', f"{axis['name']} · {row['id']} · {label}", info,
                  parent=check_id, axis=axis['id'], caseId=row['id'], status='review' if issue else 'ok',
                  ms=round(before['ms'] + after['ms'], 3))
    notes = ['离线合成回放。只评估列明的行为，未调用正式模型，不改线上策略。',
             '同一题的两版使用相同输入。耗时为本地执行时间，不含线上推理。',
             '人工标记与附加文字盲评单独保留，不改动自动评分。']
    if previous:
        notes.append('中间轮次只统计当时已执行且可比的题。新增题目不补推历史成绩。')
    if released:
        notes.append(f'复盘题已在此前的轮次开封，共 {released} 题。请切到盲测查看未参与本轮改进的新题。')
    if omitted:
        message = f'{len(omitted)} 题曾变更输入、预期或旧版判定，受影响的历史观测已单列。'
        notes.append(message)
        event('H100', 'review', '隔离不可比的旧记录', message + '题号为 ' + '、'.join(omitted),
              parent=gate, status='review')
    needs_review = diff['failed'] or any(r['after'].get('contentPass') is False for r in rows)
    # CLI runs also show the progression, even without an attached collaboration trace.
    for batch in rounds[1:]:
        score = batch['counts'].values()
        total = sum(x['total'] for x in score)
        if not total:
            continue
        passed = sum(x['passed'] for x in score)
        event('H100', '实验轮次', batch['label'] + ' · 同题回放',
              f"本报告中可比的 {total} 道题命中 {passed} 道。版本 {batch['version'][:12]}。",
              at=batch['at'], status='review' if passed < total else 'ok', roundId=batch['id'])
    events.sort(key=lambda e: e['at'])
    event('H100', 'finish', '封存本次回放', '全部结果保留，含错误与回退。', parent=parent,
          status='review' if needs_review else 'ok')
    report = dict(schema=1, runId=run_id, createdAt=created, baseline=BASE, candidate=fingerprint,
                  dataset=dataset, sources=source, priorInputs=sorted(exposed), axes=axes,
                  cases=rows, events=events, rounds=rounds,
                  notes=notes, reviews=reviews, excludedHistory=omitted, summary=diff, durationMs=elapsed(start))
    if groups:
        report['groups'] = groups
    return report


def snapshot(report):
    """Portable, offline report. No external assets, no executable user-provided markup."""
    html = (ROOT / 'learning.html').read_text(encoding='utf-8')
    style = (ROOT / 'learning.css').read_text(encoding='utf-8')
    script = (ROOT / 'learning.js').read_text(encoding='utf-8')
    # Run the same script after the document is parsed, as in its deferred web version.
    data = encode(report).replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    html = html.replace('<link rel="stylesheet" href="learning.css">', '<style>' + style + '</style>')
    html = html.replace('<script defer src="learning.js"></script>', '')
    return html.replace('</body>', f'<script>window.LEARNING_REPORT={data};</script>\n<script>{script}</script></body>')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def read_holdout(path, manifest, *, with_groups=False):
    data = Path(path).read_bytes()
    seal = read_json(manifest)
    if hashlib.sha256(data).hexdigest() != seal['sha256']:
        raise ValueError('独立题集与事先封存的指纹不同。')
    if not with_groups:
        return json.loads(data)
    groups = None
    if 'groupsSha256' in seal:
        raw = Path(manifest).with_name('groups.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != seal['groupsSha256']:
            raise ValueError('变式分组与事先封存的指纹不同。')
        groups = json.loads(raw)
        if not groups:
            raise ValueError('封存的分组不能为空。')
    return json.loads(data), groups


def main():
    parser = argparse.ArgumentParser(description='癸癸 · 学习实验室（合成样本、本地回放）')
    parser.add_argument('--out', type=Path, help='本轮输出目录，保留 JSON 和独立 HTML')
    parser.add_argument('--holdout', type=Path, help='封存题 JSON，旁边需要 manifest.json')
    parser.add_argument('--reviewed', type=Path, help='已公开复盘的上批盲题，照原始 manifest.json 校验')
    parser.add_argument('--extra', type=Path, help='追加的已审题目，格式为按能力分组的 JSON')
    parser.add_argument('--checks', type=Path, help='另列的公开样本内容核对规则，按题号索引')
    parser.add_argument('--previous', type=Path, help='同一基线的上一轮 JSON 报告')
    parser.add_argument('--common-only', action='store_true', help='历史有变更时，保留可比部分并逐题列出剔除项')
    parser.add_argument('--feedback', type=Path, help='从上一轮导出的人工标记，独立于正确率')
    parser.add_argument('--serve', action='store_true', help='仅在本机浏览器启动，退出时按 Ctrl+C')
    parser.add_argument('--report', type=Path, help='直接打开已有报告，不重新计分')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        request = json.load(sys.stdin)
        try:
            result = run(request, probe=request is not None)
            if request is not None:
                result = dict(result['cases'][0], probeVersion=result['candidate'], probeBaseline=result['baseline'])
        except ValueError as exc:
            print(encode({'invalid': str(exc)}))
            return
        print(encode(result))
        return
    if args.common_only and not args.previous:
        parser.error('只对比相同题目需要指定 --previous。')
    if args.report and (args.holdout or args.reviewed or args.extra or args.previous or args.feedback or args.checks):
        parser.error('打开存档与重跑请分别执行。')
    if args.report:
        report = read_json(args.report)
        check_record(report)
    else:
        inputs, groups = {}, None
        if args.holdout:
            inputs['holdout'], groups = read_holdout(args.holdout, args.holdout.with_name('manifest.json'),
                                                     with_groups=True)
        if args.extra:
            inputs['feedback'] = read_json(args.extra)
        if args.reviewed:
            inputs['reviewed'] = read_holdout(args.reviewed, args.reviewed.with_name('manifest.json'))
        report = run(inputs, common_only=args.common_only, groups=groups,
                     checks=read_json(args.checks) if args.checks else None,
                     previous=read_json(args.previous) if args.previous else None,
                     feedback=read_json(args.feedback) if args.feedback else None)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, content in [('report.json', encode(report)), ('index.html', snapshot(report))]:
            (args.out / name).write_text(content, encoding='utf-8')
        print((args.out / 'index.html').resolve())
    if args.serve:
        from learning_http import serve
        serve(report)
    elif not args.out:
        print(encode(report))


if __name__ == '__main__':
    main()
