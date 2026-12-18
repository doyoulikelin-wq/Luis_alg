"""Generate a read-only deployment check. Host paths are configured at execution time."""
from argparse import ArgumentParser
import hashlib
import inspect
import json
from pathlib import Path


def check(expected, links, template):
    from collections import Counter
    import hashlib
    from itertools import chain
    import json
    from pathlib import Path
    import os
    import re
    import sqlite3
    import sys
    import uuid

    def configured(key):
        name = 'GUIGUI_' + key
        path = Path(os.environ.get(name, ''))
        if not path.is_absolute():
            raise SystemExit(f'请设置 {name} 的绝对路径')
        return path.resolve(strict=True)

    folders = {key: configured(key) for key in
               ('APP_DIR', 'TOOLS_DIR', 'UNIT_DIR', 'PROXY_DIR', 'ASR_DIR')}
    app, tools = folders['APP_DIR'], folders['TOOLS_DIR']
    gx = configured('GX_DIR')
    library = configured('MATERIAL_ROOT')
    archive = configured('DB')
    classics_db = configured('CLASSICS_DB')
    corpus = configured('CORPUS_DIR')
    sys.path[:0] = [str(app), str(tools)]

    def require(ok, message):
        if not ok:
            raise SystemExit(message)

    def read(path):
        return json.loads(path.read_text(encoding='utf-8'))

    for (folder, name), digest in expected.items():
        data = (folders[folder] / name).read_bytes()
        if template and name == 'identity.py':
            data = re.sub(rb"(?m)^OWNER = '[^']+'$", b"OWNER = 'reserved-owner'", data)
        require(hashlib.sha256(data).hexdigest() == digest, f'部署文件与清单不符 {folder}/{name}')
    print(f'已核对 {len(expected)} 个部署文件。')

    import classics_search as search
    import material_works
    import materials
    from prepare_material_corpus import BOOKS

    db = sqlite3.connect(archive.as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    db.execute('BEGIN')
    catalogue, paths = material_works.catalogue()
    files = {r['relative_path']: r for r in db.execute(
        "SELECT id,relative_path,name,size FROM lab_materials WHERE origin='archive' AND state='ready'")}
    originals = {path: sha for path, sha, _ in BOOKS}
    excerpts = {'档案原文/' + r['filename']: r for r in read(tools / 'material_excerpt_index.json')}
    receipt = {r['path']: r for r in read(library.parent / 'provenance.json')}
    titles = read(library.parent / 'titles.json')
    require(set(files) == set(json.loads(paths)) == set(titles) == set(receipt) == originals.keys() | excerpts.keys(),
            '归档文件、发布清单、书目或数据库范围不一致')
    for path, row in files.items():
        record = receipt[path]
        data = (library / path).read_bytes()
        mid = str(uuid.uuid5(materials.ARCHIVE_NAMESPACE, path))
        require(row['id'] == mid and row['name'] == record['title'] == titles[path]
                and row['size'] == record['bytes'] == len(data)
                and hashlib.sha256(data).hexdigest() == record['sha256'], f'文件有差异 {mid}')
        if path in originals:
            require(originals[path] == record['sha256'], f'原件已变更 {mid}')
        else:
            item = excerpts[path]
            body = data.split(b'\n\n', 1)[1].removesuffix(b'\n')
            require(all(record.get(k) == v for k, v in item.items())
                    and hashlib.sha256(body).hexdigest() == item['body_sha256'], f'摘录已变更 {mid}')
    visible = set()
    for wid, work in catalogue.items():
        detail = material_works.get_work(db, 'readonly', wid)
        require(detail['title'] == work['title'] and detail['coverage'] == work['coverage'], f'作品状态不符 {wid}')
        visible.update(i['material']['id'] for e in detail['editions'] for i in e['items'])
    require(visible == {row['id'] for row in files.values()}, '资料详情展示范围与归档不符')
    for table in ('lab_material_ratings', 'lab_material_comments'):
        missing = db.execute(f"SELECT count(*) FROM {table} r LEFT JOIN lab_materials m ON m.id=r.material "
                             "WHERE m.id IS NULL OR m.state!='ready'").fetchone()[0]
        require(not missing, f'{table} 有 {missing} 项关联到缺失资料')
    uploads = db.execute("SELECT count(*) FROM lab_materials WHERE origin='upload' AND state='ready'").fetchone()[0]
    print(f'目录 {len(catalogue)} 项，原件 {len(originals)}，摘录 {len(excerpts)}，另有未归并上传 {uploads}。')
    print('星评、资料评论、测试完成轮数、含引用轮数', tuple(db.execute(
        "SELECT (SELECT count(*) FROM lab_material_ratings),(SELECT count(*) FROM lab_material_comments),"
        "count(*),coalesce(sum(json_array_length(citations)>0),0) FROM lab_turns WHERE status='completed'").fetchone()))
    db.close()

    seed = gx / 'evidence_seed.json'
    evidence = read(seed)
    sources = {s['source_id']: s for s in evidence['sources']}
    passages = {p['passage_id']: p for p in evidence['passages']}
    route = read(app / 'classics.json')['entries']
    require([p['id'] for p in links['entries']] == [p['id'] for p in route], '路由条目与卷页索引不一致')
    for link, entry in zip(links['entries'], route):
        pid = link['id']
        p = passages[pid]
        src = sources[p['source_id']]
        f = links['materials'][link['material_id']]
        require((src['title'], p['section'], p['support_scope']) == (entry['book'], entry['chapter'], entry['scope'])
                and p['source_id'] == link['source_id'] and p['quote_sha256'] == link['quote_sha256']
                and p['pdf_pages'] == link['pdf_pages'] and p['printed_pages'] == link['printed_pages']
                and src['content_sha256'] == link['source_sha256']
                and src[link['link_basis']] == f['pdf_sha256'] == receipt[f['relative_path']]['sha256']
                and files[f['relative_path']]['id'] == link['material_id'], f'卷页或来源已变更 {pid}')
        hits = search.exact_matches(p['quote'], f"《{entry['book']}》{entry['chapter']}", limit=8)
        require(pid in hits, f'检索库未能按原句核引 {pid}')
        if link['link_basis'] == 'book_pdf_sha256':
            require([src['source_pdf_page']] == link['pdf_pages'], f'父本页码已变更 {pid}')

    classics = sqlite3.connect(classics_db.as_uri() + '?mode=ro', uri=True)
    indexed = {r[0]: r[1:] for r in classics.execute(
        'SELECT id,book,chapter,quote,scope,source_kind,sha,heading,lookup FROM passages')}
    classics.close()
    counts = Counter()
    for pid, r, tags in chain(search.gx_rows(seed, gx / 'universal_sources.json'),
                              search.corpus_rows(corpus)):
        kind = 'gx' if pid.startswith('gx-') else 'tx' if pid.startswith('tx-') else 'seed'
        scope = r['scope'] if kind == 'seed' else ''
        require(indexed.pop(pid, None) == (r['book'], r['chapter'], r['quote'], r['scope'], r['source_kind'],
                search.digest(r['quote']), search.norm(r['chapter'] + ' ' + tags), search.norm(r['quote'] + ' ' + scope)),
                f'线上检索记录或检索字段不符 {pid}')
        counts[kind] += 1
    require(not indexed and counts['seed'] == len(route), '检索库存在额外记录或路由数量不一致')
    print(f'核对 {len(route)} 条路由的原句命中及 {len(links["materials"])} 份 PDF，逐项匹配 {sum(counts.values())} 条检索记录', dict(counts))


def program(server_dir=None):
    root = Path(__file__).resolve().parents[1]
    from prepare_dao import expected
    source = server_dir or root / 'server'
    mapping = {('APP_DIR', str(name)): digest for name, digest in expected()}
    for path in (root / 'server').iterdir():
        name = path.name
        if name in ('material_excerpts.py', 'material_excerpt_index.json', 'prepare_material_corpus.py'):
            folder = 'TOOLS_DIR'
        elif name in ('guigui.service', 'guigui-island.service', 'guigui-island.timer', 'guigui-asr.service'):
            folder = 'UNIT_DIR'
        elif name == 'guigui.conf':
            folder = 'PROXY_DIR'
        elif path.suffix in {'.py', '.js', '.json', '.html', '.css'} and not name.startswith(('test_', 'build_')) and name != 'check_catalog.py':
            folder = 'APP_DIR'
        else:
            continue
        mapping[folder, name] = hashlib.sha256((source / name).read_bytes()).hexdigest()
    mapping['ASR_DIR', 'dao_voice.py'] = mapping['APP_DIR', 'dao_voice.py']
    links = json.loads((root / 'materials/classic_links.json').read_text(encoding='utf-8'))
    return inspect.getsource(check) + f'\ncheck({mapping!r}, {links!r}, {server_dir is None})\n'


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--server-dir', type=Path, help='本机已按部署配置准备的服务目录，默认比较仓库模板')
    print(program(parser.parse_args().server_dir))
