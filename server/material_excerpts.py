"""Reproduce reviewed excerpts from immutable handoff objects using recorded character spans."""
import gzip
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path


def extract_span(text, piece):
    if 'pointer' in piece:
        value = json.loads(text)
        pointer = piece['pointer']
        if pointer and not pointer.startswith('/'):
            raise ValueError('invalid JSON pointer')
        for token in pointer.split('/')[1:]:
            key = token.replace('~1', '/').replace('~0', '~')
            value = value[int(key)] if isinstance(value, list) else value[key]
        if not isinstance(value, str):
            raise ValueError('excerpt must refer to a string')
        text = value
    start, end = piece['start'], piece['end']
    if not 0 <= start < end <= len(text):
        raise ValueError('source span outside of archived text')
    return text[start:end]


def project(library, gid, con, archive_fd, open_original, titles, receipt):
    index = Path(__file__).with_name('material_excerpt_index.json')
    records = json.loads(index.read_text(encoding='utf-8'))

    @lru_cache(maxsize=3)
    def source(path, digest):
        row = con.execute("""SELECT e.size,e.metadata_json,o.relative_path FROM entries e
            JOIN objects o ON o.sha256=e.sha256 AND o.size=e.size
            WHERE e.kind='file' AND e.path=? AND e.sha256=?""", (path, digest)).fetchone()
        if row is None or row[2] != f'03_唯一内容/sha256/{digest[:2]}/{digest}':
            raise ValueError(f'absent original: {path}')
        with open_original(archive_fd, row[2]) as file:
            raw = file.read()
        if len(raw) != row[0] or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f'original changed: {path}')
        if raw.startswith(b'\x1f\x8b'):
            raw = gzip.decompress(raw)
        return raw.decode('utf-8'), json.loads(row[1])['mtime_ns']

    for record in records:
        parts = []
        paths = {}
        for piece in record['pieces']:
            path = piece.get('source_path', record['source_path'])
            digest = piece.get('source_sha256', record['source_sha256'])
            text, mtime = source(path, digest)
            paths[path] = mtime
            parts.append(extract_span(text, piece))
        body = record.get('join', '\n\n').join(parts)
        if not body.strip() or hashlib.sha256(body.encode()).hexdigest() != record['body_sha256']:
            raise ValueError(f'excerpt did not reproduce: {record["title"]}')
        filename = record['filename']
        if not filename.endswith('.txt') or Path(filename).name != filename or '\\' in filename:
            raise ValueError('invalid excerpt filename')
        rel = '档案原文/' + filename
        dest = library / rel
        dest.parent.mkdir(exist_ok=True)
        header = [record['title'], '保存范围　' + record['status']]
        if '节录' in record['status'] or '节录' in record['title']:
            header.append('阅读说明　各段按存档顺序排列，段落之间可能有未保存的文字。')
        urls = dict.fromkeys([record.get('source_url'), *(p.get('source_url') for p in record['pieces'])])
        header.extend('来源　' + url for url in urls if url)
        for key, label in [('printed_pages','底本定位'), ('source_relation','版本说明')]:
            if value := record.get(key):
                header.append(label + '　' + value)
        header.extend('交付路径　' + path for path in paths)
        content = ('\n'.join(header) + '\n\n' + body + '\n').encode('utf-8')
        with dest.open('xb') as file:
            file.write(content)
        mtime = max(paths.values())
        os.utime(dest, ns=(mtime, mtime))
        os.chown(dest, -1, gid)
        dest.chmod(0o440)
        titles[rel] = record['title']
        receipt.append(dict(record, path=rel, sha256=hashlib.sha256(content).hexdigest(),
                            bytes=len(content), mtime_ns=mtime))
