#!/usr/bin/env python3
"""从已获授权的穷通宝鉴工作录文构建服务端专用引文包。"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from bazi_universal_120_v2 import QIONGTONG_120

RELATIONSHIPS = {
    'explicit_pair': '该段支持规范表 6.1 本命日干与生月的基本尊佐取用，仅作本格静态方法依据。',
    'chapter_context': '该段给出相关取用背景，其文字未明确规范表中的完整尊佐次序。',
    'conditional_or_variant': '原文有季节分段、格局条件或多种取用，本段只供对照。',
    'different_order': '本段取用顺序与规范的尊佐顺序有别。',
    'different_pair': '本段给出的优先用干与规范的尊佐组合有别。',
}
LOCATIONS = ROOT / 'rules' / 'universal_source_locations.json'
TEXT_LINE = re.compile(r'^(?:(.+?)｜)?L(\d+)(?:｜|: )(.+)$')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_citation(cell, locator, title, sources, archives):
    source_id = locator['source']
    source = sources[source_id]
    source_line = locator['source_line']
    file_line = locator['file_line']
    line = archives[source_id][file_line - 1]
    match = TEXT_LINE.fullmatch(line)
    if not match or int(match[2]) != source_line:
        raise ValueError(f"{cell} 电子录文行号不符")
    passage_id = match[1] or f'{source_id}-L{source_line}'
    start, end = locator['quote_start'], locator['quote_end']
    quote = match[3][start:end]
    if (passage_id != locator['passage_id'] or not 0 <= start < end <= len(match[3])
            or digest(quote.encode('utf-8')) != locator['quote_sha256']):
        raise ValueError(f"{cell} 原文定位或引文哈希不符")
    relationship = locator['relationship']
    direct = relationship == 'explicit_pair'
    return {
        'title': title, 'section': locator['section'], 'passage_id': passage_id,
        'quote': quote, 'quote_sha256': locator['quote_sha256'], 'edition': source['edition'],
        'proof_scope': 'static_cell_primary_secondary_only' if direct else 'source_context_only',
        'rule_id': f'GX-120-TOPK-V2::{cell[0]}-{cell[1]}',
        'source_id': source_id, 'source_url': source['source_url'], 'source_filename': source['file'],
        'source_sha256': source['sha256'], 'source_line': source_line, 'file_line': file_line,
        'quote_start': start, 'quote_end': end, 'source_medium': 'archived_electronic_transcription',
        'source_kind': 'classical_primary_body',
        'page_location': f'电子工作录文第 {file_line} 行（原段 {passage_id}，电子原行 L{source_line}）',
        'transcription_note': '原句逐字取自所列电子工作录文，行号属于固定版本电子文本。1937 年乾乾书社本的影像页码及异文须另行校勘。',
        'source_layer_attribution': '电子工作录文本；引用坐标属于此电子版，未据 1937 年乾乾书社影像逐字校勘。',
        'verification_status': 'archived_source_and_excerpt_hash_verified',
        'relationship': relationship, 'support_scope': RELATIONSHIPS[relationship],
        'does_not_support': ['每个具体命局都应取同一组用干', '各系数和数值', '流层评分', '32 动作与 32 方向次序'],
        'claim_role': 'method_basis' if direct else 'chapter_context',
        'attached_to_confirmed_result': direct,
    }


def build(source_root, locations=LOCATIONS):
    manifest = json.loads(locations.read_text(encoding='utf-8'))
    expected = {day + month: ''.join(pair) for day, row in QIONGTONG_120.items() for month, pair in row.items()}
    if set(manifest['cells']) != set(expected):
        raise ValueError('引文定位表与 120 格规则集不一致')
    archives = {}
    for source_id, source in manifest['sources'].items():
        raw = (source_root / source['file']).read_bytes()
        if digest(raw) != source['sha256']:
            raise ValueError(f"{source_id} 工作录文与已固定版本的哈希不一致")
        archives[source_id] = raw.decode('utf-8').splitlines()

    cells = {}
    for cell, locator in manifest['cells'].items():
        if locator['pair'] != expected[cell]:
            raise ValueError(f"{cell} 尊佐绑定已过期，请重新核对")
        citations = []
        context = []
        for entry in (locator, *locator.get('other_passages', [])):
            item = read_citation(cell, entry, manifest['title'], manifest['sources'], archives)
            if 'review_note' in locator:
                item['review_note'] = locator['review_note']
            (citations if item['attached_to_confirmed_result'] else context).append(item)
        cells[cell] = {'classical_citations': citations, 'source_context': context}
    return {'schema': 'gx.universal-source-pack.v1', 'locations_sha256': digest(locations.read_bytes()),
            'cells': cells}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True, help='私有 sources/texts 目录')
    parser.add_argument('--output', '--out', type=Path, required=True, help='私有 universal_sources.json 输出位置')
    args = parser.parse_args()
    repository = ROOT.parent
    if repository == args.output.resolve() or repository in args.output.resolve().parents:
        # The repo already reserves .local for unversioned private assets.
        private_dir = ROOT / '.local'
        if private_dir not in args.output.resolve().parents:
            parser.error('含正文的引文包请写入仓库外或已忽略的 .local 目录')
    pack = build(args.source_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=args.output.parent, delete=False) as out:
            temp = out.name
            json.dump(pack, out, ensure_ascii=False, indent=2)
            out.write('\n')
        os.replace(temp, args.output)
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
    counts = Counter((row['classical_citations'] or row['source_context'])[0]['relationship']
                     for row in pack['cells'].values())
    print(json.dumps({'cells': len(pack['cells']), 'relationships': counts,
                      'sha256': digest(args.output.read_bytes())}, ensure_ascii=False))


if __name__ == '__main__':
    main()
