"""Prepare a new read-only library from the source archive's verified editions.

The output contains library/, display titles and an operator-only provenance receipt.
The operator activates the prepared directory only after indexing and preview checks.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
import tempfile

import material_excerpts


# One original manifest path per edition. Historical aliases remain in the receipt.
BOOKS = (
    ('outputs/Part1_整盘取用与算法解释_研究增量_rev180/06_原典/子平真诠_上海世界图书馆发行本_NLC所藏_年代未定.pdf',
     '71402a780b0351b54edf121a51bc4a4a4ce5896496c35b954563ee06f1a6f620', '子平真诠 · 上海世界图书馆本'),
    ('work/rev219_reforming_metal_whole_research/source/NLC416-13jh000624-42998.pdf',
     'b90f9e722407fed6d564300eb71cbae55014f6a35a849ce9e2b940fae4b915bd', '三命通会 · 上海文明书局本（馆藏号 42998，卷四至六、十至十二）'),
    ('work/rev244_public_source_downloads/NLC416-13jh000156-94145.pdf',
     'c6eac6fca6411e45cb801f9b771aca6dd6a6d2dfb57ecc36ea5f42ecf1ac8bf9', '三命通会 · 上海文明书局本（馆藏号 94145，卷一至三、七至九）'),
    ('work/rev248_follow_primary_and_Ren_source/SSID-11335994_滴天髓闡微.pdf',
     'd6a7d1daf6513ce9fb9940ff8331b96804c10cdafbeac00d4d3d0a37229e1803', '滴天髓闡微'),
    ('work/mingli_yueyan_reference.pdf',
     'bb3952e09cb4aac8cd0778291f29c0100529e8e9e8cd0c4ee27118fbbc0922d5', '精选命理约言'),
    ('work/rev273_national_region_source_batch/source_research/People_fcyym_20230901_page14.pdf',
     '0492dd26f6b20382d530437804733d225699b9a76a8ac55d8d11400dfe03cd45', '跟着《封神》去打卡 · 《讽刺与幽默》2023年9月1日第14版'),
    ('work/rev273_national_region_source_batch/source_research/Qinghai_encyclopedia_reflow.pdf',
     'e47ba20fb5ac1af222a4a3cc885e591dac56ec01ff4569a8c3ffefe065d70a95', '中国大百科全书·中国地理 · 电子重排本'),
    ('work/rev330_modern_seven_region_source_data/source/Sohu2020_GD_HK_MO_candidate_raw.html',
     '040aeaad80118f1fe5afe36d8de21c44673b7b7891cbadd024ba20ca05e0b2a3', '中国古代“天下九州”是怎么来的？你的老家在哪个州？'),
    ('work/rev70_region_Rn_source_increment/source/FJ_complete_article_web_extract_snapshot.txt',
     'a8bfaea79e8b773e0c33b297dbea1ffc0bfb195d619f543fb64d4bdc6e88f8a7', '福建在蓝厅等你！ · 福州新闻网'),
    ('work/rev61_food_finance/root_source_web_read_receipt.txt',
     'e06dcae3c78e1bc74ee8366b3fec695e3240520889e17622208010611d912902', '常先·易古籍书库 · 两页网页录文「节录」'),
    ('work/rev61_food_finance/source_web_read_receipt.txt',
     'd312b9854e470706ce0842ba46c179b95efeabf0be0d8102620e35d60b189e51', '常先·易古籍书库 · 五页网页录文「节录」'),
    ('work/rev325_Qianlong_directed_clash/reference_only_material/NLSat_IJCAR2012_primary_author.pdf',
     '3da617ab19dc240fddb2c19544f1d900535b80561d877d5095d314b1f2c5f317', 'Solving Nonlinear Arithmetic · IJCAR 2012 会议幻灯'),
    ('work/rev325_Qianlong_directed_clash/reference_only_material/Programming_Z3_official.html',
     '3e99f2756a2da198379a2570670290827a120eebc236ae79dc8cc0ada3feaac1', 'Programming Z3'),
    ('work/rev325_Qianlong_directed_clash/reference_only_material/Z3_Arithmetic_official_guide.html',
     'c2bd4d73d87bab0fa21611245fa5165f453d89f67ef1ee6a15897d7e052e5dfd', 'Z3 Arithmetic · 官方指南'),
    ('work/rev67_national_region_points/source/GeoNames_about.html',
     '7589d074302a6d856abc776d786cb91887ebbb5ebd4a85a063957e308e21d64c', 'GeoNames 地名数据库 · 官方来源说明'),
    ('work/rev67_national_region_points/source/readme.txt',
     'b1957379b6c1242c700c98ac9a8aa0a09f56c3c0a50ee72175527005f48ef2c5', 'GeoNames 地名资料摘取文件 · 官方字段与格式说明'),
)


@contextlib.contextmanager
def open_original(root_fd, relative):
    parts = PurePosixPath(relative).parts
    if not parts or any(p in ('/', '.', '..') for p in parts):
        raise ValueError('invalid archive path')
    fd = os.dup(root_fd)
    try:
        for component in parts[:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, 'rb') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError('original is not a regular file')
            yield handle
    finally:
        os.close(fd)


def checked_copy(source, dest, size, digest):
    if os.fstat(source.fileno()).st_size != size:
        raise ValueError(f'original size mismatch: {dest.name}')
    check = hashlib.sha256()
    with dest.open('xb') as out:
        while data := source.read(1024 * 1024):
            out.write(data)
            check.update(data)
    if check.hexdigest() != digest or dest.stat().st_size != size:
        raise ValueError(f'original hash mismatch: {dest.name}')


def build(archive, output, group):
    import grp
    gid = grp.getgrnam(group).gr_gid
    if output.exists():
        raise ValueError('release directory already exists')
    stage = Path(tempfile.mkdtemp(prefix='.corpus-', dir=output.parent))
    archive_fd = os.open(archive, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        library = stage / 'library'
        library.mkdir()
        receipt = []
        titles = {}
        with open_original(archive_fd, 'manifest.sqlite') as file:
            uri = f'file:/proc/self/fd/{file.fileno()}?mode=ro&immutable=1'
            with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
                con.execute('PRAGMA query_only=ON')
                con.execute('PRAGMA trusted_schema=OFF')
                for rel, digest, title in BOOKS:
                    row = con.execute("""SELECT e.size,e.metadata_json,o.relative_path FROM entries e
                        JOIN objects o ON o.sha256=e.sha256 AND o.size=e.size
                        WHERE e.kind='file' AND e.path=? AND e.sha256=?""", (rel, digest)).fetchone()
                    if row is None:
                        raise ValueError(f'reviewed edition missing from delivery: {rel}')
                    size, metadata, object_path = row
                    if object_path != f'03_唯一内容/sha256/{digest[:2]}/{digest}':
                        raise ValueError(f'unexpected storage location: {rel}')
                    dest = library / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with open_original(archive_fd, object_path) as source:
                        checked_copy(source, dest, size, digest)
                    mtime = json.loads(metadata)['mtime_ns']
                    if type(mtime) != int:
                        raise ValueError(f'missing original modification time: {rel}')
                    os.utime(dest, ns=(mtime, mtime))
                    os.chown(dest, -1, gid)
                    dest.chmod(0o440)
                    aliases = [r[0] for r in con.execute("SELECT path FROM entries WHERE kind='file' AND sha256=? ORDER BY path", (digest,))]
                    receipt.append(dict(path=rel,title=title,sha256=digest,bytes=size,mtime_ns=mtime,aliases=aliases))
                    titles[rel] = title
                material_excerpts.project(library, gid, con, archive_fd, open_original, titles, receipt)
        for root, _, _ in os.walk(library):
            os.chown(root, -1, gid)
            os.chmod(root, 0o550)
        for name, data, mode in (('titles.json', titles, 0o440), ('provenance.json', receipt, 0o400)):
            metadata_file = stage / name
            metadata_file.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
            os.chown(metadata_file, -1, gid)
            metadata_file.chmod(mode)
        os.chown(stage, -1, gid)
        stage.chmod(0o550)
        stage.rename(output)
        print(f'Prepared {len(receipt)} editions, {sum(r["bytes"] for r in receipt)} verified bytes.')
    except BaseException:
        shutil.rmtree(stage)
        raise
    finally:
        os.close(archive_fd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True, help='Part1 directory containing manifest.sqlite')
    parser.add_argument('--output', type=Path, required=True, help='new version directory')
    parser.add_argument('--group', default='guigui', help='read-only service group')
    args = parser.parse_args()
    build(args.archive, args.output, args.group)
