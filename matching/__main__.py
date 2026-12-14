"""Run with python3 -B -m matching FILE [--text]."""
import argparse
import json
from pathlib import Path
import sys

from .api import analyze


def _direction(d):
    name = max(d['by_pillar'], key=lambda k: abs(d['by_pillar'][k]))
    term = max(d['terms'], key=lambda k: abs(d['terms'][k]))
    scope = {1: '预算和权重复核为正', -1: '预算和权重复核为负', 0: '预算或权重敏感'}[d['stress_sign']]
    if d['added_mass'] == 0:
        scope = '无接触输入'
    yield (f"  {d['source']} → {d['receiver']}   匹配差 {d['fit']:+.5f}   "
           f"原增量 {d['delta']:+.5f}   等量轮换 {d['rotation_delta']:+.5f}   {scope}")
    if d['delta'] > 0 and d['fit'] < 0:
        yield '    相对独处有所上升，但低于等量轮换的平均值。'
    if any(d['by_pillar'].values()):
        yield (f"    对方日干为{d['day_role']}。按来源柱看，{name}柱贡献最大 "
               f"{d['by_pillar'][name]:+.5f}。按效用看，{term}项影响最大 {d['terms'][term]:+.5f}。")


def reading(answer):
    yield f"{answer['model']} · 双人与群体关系试算 · 外来份额上限 {answer['budget']:.1%}"
    yield '匹配差以独处和等量轮换中较高的一项为基准。数值为模型效用差，不表示成功率。'
    yield ''
    yield '单独配对 · 双向满接触，按较低一方的匹配差排序'
    for p in sorted(answer['pairs'], key=lambda item: item.get('rank', float('inf'))):
        name = ' × '.join(p['ids'])
        if p['status'] == 'hour_range':
            yield f"{name} · 缺时，{len(p['samples'])} 组时柱组合，不参与排名"
            for i, bounds in p['ranges'].items():
                yield f"  {i} 接收方向   {bounds['low']:+.5f} 至 {bounds['high']:+.5f}"
            continue
        yield f"{p['rank']}. {name}   {p['summary']['pattern']}"
        day_edges = [e['name'] for e in p['relations'] if len(e['at']) == 2
                     and all(slot.startswith('日') for _, slot, _ in e['at'])]
        if day_edges:
            yield f"  日柱 {'、'.join(p['day_pillars'])} 有{'、'.join(day_edges)}，按柱位计入一次。"
        for d in p['directions']:
            yield from _direction(d)
            for lo, hi in p['sweep']['reversals'][d['receiver']]:
                yield f"    接触强度约 {(lo+hi)/2:.4f} 时检出方向反转。"
        rule = p['marriage']
        if rule['status'] != 'not_applicable':
            tag = {'hit': '两档均满足', 'miss': '两档均未满足', 'split': '两档分歧',
                   'unknown': '资料未定'}[rule['status']]
            yield f"  《神峰通考》比劫、食伤条件 · {tag}，单列核对。"
    if answer['missing_hours']:
        yield '时柱未定，保留逐对范围，整组结果待定。'
        return
    group = answer['group']
    if len(group['people']) > 2 or group['contacts'] is not None:
        yield ''
        yield '同组接触 · 按指定接触矩阵求稳态'
        for i, d in group['people'].items():
            yield (f"  {i}   匹配差 {d['fit']:+.5f}   三人规则影响 {d['three_way_effect']:+.5f}   "
                   f"转传影响 {d['relay_effect']:+.5f}")
        if group['removals']:
            yield '加入该人带来的变化 · 保持其他份额 / 重新分配份额'
            for r in group['removals']:
                text = '，'.join(f"{i} {v:+.5f} / {r['renormalized'][i]:+.5f}" for i, v in r['frozen'].items())
                yield f"  加入 {r['removed']}   {text}"
    if answer['timeline']:
        yield ''
        yield '连续接触 · 各阶段末轮的匹配差'
        for f in answer['timeline']:
            end = f['path'][-1]
            text = '，'.join(f'{i} {v:+.5f}' for i, v in end['fit'].items())
            yield f"  {f['label']} · {end['turn']} 轮   {text}"


def main():
    parser = argparse.ArgumentParser(description='GX 双人及多人八字关系试算')
    parser.add_argument('file', help='JSON 文件，- 表示标准输入')
    parser.add_argument('--text', action='store_true', help='输出中文摘要')
    args = parser.parse_args()
    try:
        raw = sys.stdin.read() if args.file == '-' else Path(args.file).read_text(encoding='utf-8')
        answer = analyze(json.loads(raw))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.text:
        print(*reading(answer), sep='\n')
    else:
        print(json.dumps(answer, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
