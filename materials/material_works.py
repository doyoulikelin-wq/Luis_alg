"""Work-level catalogue over the original, individually reviewable material records."""
from functools import lru_cache
import json
from pathlib import Path
import re

import materials
from material_storage import Fault


CATALOGUE = Path(__file__).with_name('material_works.json')
KINDS = ('book', 'article', 'other')
COVERAGE = ('full', 'partial', 'unverified')
UNASSIGNED = 'file-'


@lru_cache(maxsize=1)
def read_catalogue(path, file_version):
    # Store only data compiled from the publication, never user-specific ratings or comments.
    indexed = {}
    all_paths = set()
    for work in json.loads(path.read_text(encoding='utf-8'))['works']:
        wid = work['id']
        if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', wid) or wid.startswith(UNASSIGNED)
                or wid in indexed or work['kind'] not in KINDS or work['coverage'] not in COVERAGE
                or not work['title'] or not work['editions']):
            raise ValueError(f'invalid catalogue entry: {wid}')
        for edition in work['editions']:
            if not edition['title'] or not edition['items']:
                raise ValueError(f'empty edition: {wid}')
            for member in edition['items']:
                materials.safe_parts(member['path'])
                if member['coverage'] not in COVERAGE or not member['label']:
                    raise ValueError(f'invalid holding: {wid}')
                all_paths.add(member['path'])
        indexed[wid] = work
    return indexed, json.dumps(sorted(all_paths), ensure_ascii=False)


def catalogue():
    info = CATALOGUE.stat()
    return read_catalogue(CATALOGUE, (info.st_ino, info.st_size, info.st_mtime_ns))


def describe(work, available, *, detail=False, query=''):
    editions = []
    edition_count = 0
    found = set()
    missing = False
    terms = [work['title'], work.get('note', '')]
    for edition in work['editions']:
        members = []
        visible = [item for item in edition['items'] if item['path'] in available]
        if len(visible) < len(edition['items']):
            missing = True
        if not visible:
            continue
        edition_count += 1
        terms.append(edition['title'])
        for item in visible:
            path = item['path']
            found.add(path)
            if query:
                terms.extend((item['label'], path, available[path]['name'], item.get('note', '')))
            if detail:
                members.append({'label':item['label'], 'coverage': item['coverage'],
                                'note':item.get('note',''), 'material':available[path]})
        if detail:
            editions.append({'title':edition['title'], 'items':members})
    if not found:
        return None, False
    result = {k:work[k] for k in ('id','title','kind','coverage')}
    result.update(note=work.get('note',''), edition_count=edition_count, material_count=len(found))
    if missing and result['coverage']=='full':
        result.update(coverage='unverified', note='部分已编目版本暂不可用，完整度待复核。')
    if detail:
        result['editions'] = editions
    return result, not query or query in materials.normalize('\n'.join(terms))


def unassigned(row):
    return {'id':UNASSIGNED + row['id'], 'title':row['name'], 'kind':'unassigned',
            'coverage':'unverified', 'note':'', 'edition_count':1, 'material_count':1}


def list_works(con, *, q='', kind='', coverage='', cursor=None, limit=30):
    limit, _ = materials.page_parameters(limit, None)
    if kind not in ('', *KINDS, 'unassigned') or coverage not in ('', *COVERAGE):
        raise Fault(422, 'invalid_filter', '作品筛选条件无效。')
    if not isinstance(q, str) or len(q)>200:
        raise Fault(422, 'invalid_search', '搜索文字过长。')
    query = materials.normalize(q.strip())
    after_work = -1
    before_file = 2**63 - 1
    in_files = False
    if cursor is not None:
        match = re.fullmatch(r'([wf])-(\d{1,19})', str(cursor))
        if not match or int(match[2]) >= 2**63:
            raise Fault(422,'invalid_page','分页参数无效。')
        if match[1]=='w':
            after_work = int(match[2])
        else:
            before_file = int(match[2])
            in_files = True

    works, paths = catalogue()
    available = {r['relative_path']:r for r in con.execute(
        "SELECT name,relative_path FROM lab_materials WHERE origin='archive' AND state='ready' "
        "AND relative_path IN (SELECT value FROM json_each(?))", (paths,))}
    totals = dict.fromkeys(KINDS, 0)
    coverage_totals = {key:dict.fromkeys(COVERAGE, 0) for key in KINDS}
    page = []
    total = 0
    for index, work in enumerate(works.values()):
        summary, matches = describe(work, available, query=query)
        if summary is None:
            continue
        totals[summary['kind']] += 1
        coverage_totals[summary['kind']][summary['coverage']] += 1
        if (not matches or (kind and summary['kind'] != kind)
                or (coverage and summary['coverage'] != coverage)):
            continue
        total += 1
        if not in_files and index>after_work and len(page)<=limit:
            page.append((summary, f'w-{index}'))

    file_where = (" FROM lab_materials WHERE state='ready' AND (origin='upload' OR "
                  "relative_path NOT IN (SELECT value FROM json_each(?)))")
    totals['unassigned'] = con.execute('SELECT count(*)' + file_where, (paths,)).fetchone()[0]
    totals['materials'] = len(available) + totals['unassigned']
    if kind in ('','unassigned') and coverage in ('','unverified'):
        params = [paths]
        file_total = totals['unassigned']
        if query:
            file_where += ' AND instr(search_text,?)>0'
            params.append(query)
            file_total = con.execute('SELECT count(*)' + file_where, params).fetchone()[0]
        total += file_total
        if file_total and len(page)<=limit:
            rows = con.execute('SELECT seq,id,name'+file_where+' AND seq<? ORDER BY seq DESC LIMIT ?',
                               (*params, before_file, limit+1-len(page)))
            page.extend((unassigned(r), f'f-{r["seq"]}') for r in rows)
    return {'works':[r for r,_ in page[:limit]], 'total':total,
            'next_cursor':page[limit-1][1] if len(page)>limit else None,
            'totals':totals, 'coverage_totals':coverage_totals}


def get_work(con, account, wid):
    works, paths = catalogue()
    if wid.startswith(UNASSIGNED):
        mid = wid[len(UNASSIGNED):]
        row = materials.get_material(con, account, mid)
        if row['source'] is not None or row['relative_path'] not in json.loads(paths):
            summary = unassigned(row)
            summary['editions'] = [{'title':'未归并资料','items':[{'label':row['name'],
                                   'coverage':'unverified','note':'','material':row}]}]
            return summary
    elif wid in works:
        work = works[wid]
        wanted = [item['path'] for edition in work['editions'] for item in edition['items']]
        rows = con.execute(materials.MATERIAL_SELECT + " WHERE m.origin='archive' AND m.state='ready' "
                           "AND m.relative_path IN (SELECT value FROM json_each(?))",
                           (account, json.dumps(wanted, ensure_ascii=False)))
        available = {r['relative_path']: materials.item(r) for r in rows}
        summary, _ = describe(work, available, detail=True)
        if summary is not None:
            return summary
    raise Fault(404, 'work_not_found', '找不到这部作品或资料。')
