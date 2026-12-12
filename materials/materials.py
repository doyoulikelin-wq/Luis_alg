"""Shared source material catalogue. Only authenticated lab routes call these functions."""
import argparse
from contextlib import closing, contextmanager
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import unicodedata
import uuid

import material_storage as db
from material_storage import Fault


MAX_UPLOAD_BYTES = 3 * 1024 ** 3
CHUNK = 256 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_materials (
 seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, origin TEXT NOT NULL CHECK(origin IN ('archive','upload')),
 relative_path TEXT NOT NULL, file_key TEXT NOT NULL, name TEXT NOT NULL, search_text TEXT NOT NULL,
 format TEXT NOT NULL, size INTEGER NOT NULL, date TEXT NOT NULL, sha256 TEXT,
 uploader TEXT REFERENCES accounts(id) ON DELETE SET NULL, client_id TEXT,
 state TEXT NOT NULL CHECK(state IN ('ready','missing')), UNIQUE(uploader,client_id));
CREATE INDEX IF NOT EXISTS lab_materials_browse ON lab_materials(state,seq);
CREATE TABLE IF NOT EXISTS lab_material_upload_pending (
 id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS lab_material_ratings (
 material TEXT NOT NULL REFERENCES lab_materials(id) ON DELETE CASCADE,
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5), updated_at TEXT NOT NULL,
 PRIMARY KEY(material,account));
CREATE TABLE IF NOT EXISTS lab_material_comments (
 seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, material TEXT NOT NULL REFERENCES lab_materials(id) ON DELETE CASCADE,
 account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, content TEXT NOT NULL,
 created_at TEXT NOT NULL, client_id TEXT, UNIQUE(material,account,client_id));
CREATE INDEX IF NOT EXISTS lab_material_comments_browse ON lab_material_comments(material,seq);
"""
MATERIAL_SELECT = """
SELECT m.seq,m.id,m.name,m.relative_path,m.format,m.size,m.date,m.origin,u.username AS uploader,
 mine.stars AS my_rating,
 (SELECT count(*) FROM lab_material_ratings r WHERE r.material=m.id) AS rating_count,
 (SELECT avg(stars) FROM lab_material_ratings r WHERE r.material=m.id) AS rating_average,
 (SELECT count(*) FROM lab_material_comments c WHERE c.material=m.id) AS comment_count,
 latest.seq AS last_comment_seq,latest.id AS note_id,latest.content AS note_content,
 latest.created_at AS note_date,author.username AS note_author
FROM lab_materials m LEFT JOIN accounts u ON m.uploader=u.id
LEFT JOIN lab_material_ratings mine ON mine.material=m.id AND mine.account=?
LEFT JOIN lab_material_comments latest ON latest.seq=(
 SELECT max(seq) FROM lab_material_comments c WHERE c.material=m.id)
LEFT JOIN accounts author ON author.id=latest.account
"""


def initialize(con):
    con.executescript(SCHEMA)


def normalize(value):
    return unicodedata.normalize('NFC', value).casefold()


def file_format(name):
    return Path(name).suffix[1:].lower()


def archive_root():
    setting = os.environ.get('GUIGUI_MATERIAL_ROOT')
    if not setting or not os.path.isabs(setting) or setting == '/':
        raise Fault(503, 'archive_unavailable', '资料库尚未挂载。')
    # Only the operator-owned root pointer may be a symlink (versioned curated releases).
    try:
        resolved = Path(setting).resolve(strict=True)
    except (OSError, RuntimeError):
        raise Fault(503, 'archive_unavailable', '资料库尚未挂载。') from None
    if resolved == Path('/') or not resolved.is_dir():
        raise Fault(503, 'archive_unavailable', '资料库配置无效。')
    return resolved


def upload_root():
    return Path(os.environ.get('GUIGUI_MATERIAL_UPLOAD_DIR') or db.DB.parent / 'material-uploads')


def item(row):
    result = {key: row[key] for key in ('id','name','relative_path','format','size','date','my_rating',
                                        'rating_count','rating_average','comment_count')}
    result['original_name'] = Path(row['relative_path']).name
    result['source'] = ({'username':row['uploader'] or '已注销账号', 'date':row['date']}
                        if row['origin'] == 'upload' else None)
    result['latest_comment'] = ({'id':row['note_id'],'username':row['note_author'],
                                 'content':row['note_content'],'created_at':row['note_date']}
                                if row['note_id'] else None)
    return result


def not_found():
    return Fault(404, 'material_not_found', '找不到这份资料。')


def check_material(con, mid):
    if not con.execute("SELECT 1 FROM lab_materials WHERE id=? AND state='ready'", (mid,)).fetchone():
        raise not_found()


def page_parameters(limit, cursor):
    try:
        limit = int(limit)
        before = 2**63-1 if cursor is None else int(cursor)
        if not (1 <= limit <= 100 and 1 <= before <= 2**63-1):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise Fault(422,'invalid_page','分页参数无效。') from None
    return limit, before


def get_material(con, account, mid):
    row = con.execute(MATERIAL_SELECT + " WHERE m.id=? AND m.state='ready'", (account,mid)).fetchone()
    if row is None:
        raise not_found()
    return item(row)


def list_materials(con, account, *, q='', cursor=None, limit=30):
    limit, before = page_parameters(limit, cursor)
    if not isinstance(q,str) or len(q)>200:
        raise Fault(422,'invalid_search','搜索文字过长。')
    where = " WHERE m.state='ready'"
    args = []
    if q.strip():
        where += ' AND instr(m.search_text,?)>0'
        args.append(normalize(q.strip()))
    total = con.execute('SELECT count(*) FROM lab_materials m'+where, args).fetchone()[0]
    rows = con.execute(MATERIAL_SELECT + where +
                       ' AND m.seq<? ORDER BY m.seq DESC LIMIT ?', (account,*args,before,limit+1)).fetchall()
    return {'materials':[item(row) for row in rows[:limit]],'total':total,
            'next_cursor':str(rows[limit-1]['seq']) if len(rows)>limit else None}


def get_comments(con, account, mid, *, cursor=None, limit=50):
    limit, before = page_parameters(limit, cursor)
    check_material(con, mid)
    total = con.execute('SELECT count(*) FROM lab_material_comments WHERE material=?',(mid,)).fetchone()[0]
    rows = con.execute('SELECT c.seq,c.id,c.content,c.created_at,a.username FROM lab_material_comments c '
                       'JOIN accounts a ON c.account=a.id WHERE c.material=? AND c.seq<? ORDER BY c.seq DESC LIMIT ?',
                       (mid,before,limit+1)).fetchall()
    return {'comments':[{k:r[k] for k in ('id','content','created_at','username')} for r in rows[:limit]],
            'total':total,'next_cursor':str(rows[limit-1]['seq']) if len(rows)>limit else None}


def rate_material(con, account, mid, stars):
    if type(stars) is not int or not 1 <= stars <= 5:
        raise Fault(422,'invalid_rating','重要等级请选 1 至 5 星。')
    with con:
        con.execute('BEGIN IMMEDIATE')
        check_material(con, mid)
        con.execute('INSERT INTO lab_material_ratings VALUES(?,?,?,?) ON CONFLICT(material,account) DO UPDATE '
                    'SET stars=excluded.stars,updated_at=excluded.updated_at', (mid,account,stars,db.stamp()))
        return get_material(con, account, mid)


def client_key(value):
    if value is not None and (not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9._:-]{1,80}',value)):
        raise Fault(422,'invalid_client_id','提交标识无效。')
    return value


def add_comment(con, account, mid, body):
    content = body.get('content')
    if not isinstance(content,str) or not content.strip() or len(content)>16000:
        raise Fault(422,'invalid_comment','请输入 1 至 16000 字的评注。')
    key = client_key(body.get('client_id'))
    with con:
        con.execute('BEGIN IMMEDIATE')
        check_material(con,mid)
        if key:
            prior = con.execute('SELECT id,content FROM lab_material_comments WHERE material=? AND account=? AND client_id=?',
                                (mid,account,key)).fetchone()
        else:
            prior = None
        if prior:
            if prior['content'] != content:
                raise Fault(409,'client_conflict','同一提交标识对应了不同评注。')
            cid = prior['id']
        else:
            cid = str(uuid.uuid4())
            con.execute('INSERT INTO lab_material_comments(id,material,account,content,created_at,client_id) '
                        'VALUES(?,?,?,?,?,?)',(cid,mid,account,content,db.stamp(),key))
        return dict(con.execute('SELECT c.id,c.content,c.created_at,a.username FROM lab_material_comments c '
                                'JOIN accounts a ON c.account=a.id WHERE c.id=?',(cid,)).fetchone())


def safe_parts(path):
    parts = path.split('/')
    if not parts or any(not p or p in ('.','..') or '\\' in p or '\x00' in p for p in parts):
        raise ValueError('unsafe path')
    return parts


def open_beneath(root, key):
    # Anchor every component via openat: a replaced directory/symlink cannot escape the approved tree.
    parts = safe_parts(key)
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, dir_flags)
    try:
        for component in parts[:-1]:
            child = os.open(component, dir_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    file = os.fdopen(fd, 'rb')
    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        file.close()
        raise ValueError('not a regular file')
    return file


def open_material(con, mid):
    row = con.execute("SELECT id,name,relative_path,format,size,file_key,origin FROM lab_materials WHERE id=? AND state='ready'",
                      (mid,)).fetchone()
    if row is None:
        raise not_found()
    root = archive_root() if row['origin']=='archive' else upload_root()
    try:
        f = open_beneath(root, row['file_key'])
    except (ValueError, OSError):
        raise Fault(404,'material_unavailable','资料原件暂不可用。') from None
    if os.fstat(f.fileno()).st_size != row['size']:
        f.close()
        raise Fault(409,'material_changed','原件已更新，待索引刷新后可查看。')
    meta = {key:row[key] for key in ('id','format','size')}
    meta.update(name=Path(row['relative_path']).name, title=row['name'])
    return meta, f


def filename(value):
    if not isinstance(value,str):
        raise Fault(422,'invalid_filename','请提供文件名。')
    value = unicodedata.normalize('NFC',value)
    try:
        valid = (value.strip() and len(value.encode('utf8'))<=255 and len(safe_parts(value))==1
                 and not any(unicodedata.category(c) in ('Cc','Cf') for c in value))
    except (ValueError, UnicodeError):
        valid = False
    if not valid:
        raise Fault(422,'invalid_filename','文件名无效。')
    return value


@contextmanager
def upload_directory(*, exclusive=False):
    directory = upload_root()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield fd
    finally:
        os.close(fd)


def recover_uploads(con):
    # Pending rows never become public. A crash may leave their private bytes behind.
    with upload_directory(exclusive=True) as directory, con:
        con.execute('BEGIN IMMEDIATE')
        rows = con.execute('SELECT id FROM lab_material_upload_pending').fetchall()
        for row in rows:
            mid = row['id']
            if not con.execute('SELECT 1 FROM lab_materials WHERE id=?',(mid,)).fetchone():
                unlink_upload(mid,directory)
            con.execute('DELETE FROM lab_material_upload_pending WHERE id=?',(mid,))
        return len(rows)


def unlink_upload(mid, directory):
    if str(uuid.UUID(mid)) != mid:
        raise ValueError('invalid upload storage key')
    try:
        os.unlink(mid, dir_fd=directory)
    except FileNotFoundError:
        pass


def upload(con, account, name, stream, length, *, check_access=None, client_id=None):
    name = filename(name)
    client_id = client_key(client_id)
    if type(length) is not int or length < 0:
        raise Fault(411,'length_required','上传需要文件大小。')
    if length > MAX_UPLOAD_BYTES:
        raise Fault(413,'file_too_large','单份资料最多 3 GiB。')
    mid = str(uuid.uuid4())
    try:
        with upload_directory() as directory:
            with con:
                con.execute('INSERT INTO lab_material_upload_pending VALUES(?)',(mid,))
            created = False
            try:
                if shutil.disk_usage(upload_root()).free < length:
                    raise Fault(507,'insufficient_storage','可用磁盘空间不足。')
                digest = hashlib.sha256()
                fd = os.open(mid,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
                created = True
                with os.fdopen(fd,'wb') as out:
                    remaining = length
                    while remaining:
                        chunk = stream.read(min(CHUNK,remaining))
                        if not chunk or len(chunk)>remaining:
                            raise Fault(400,'incomplete_upload','上传中断，请重试。')
                        out.write(chunk)
                        digest.update(chunk)
                        remaining -= len(chunk)
                    out.flush()
                    os.fsync(out.fileno())
                os.fsync(directory)
                with con:
                    con.execute('BEGIN IMMEDIATE')
                    if check_access:
                        check_access(con)
                    h = digest.hexdigest()
                    if client_id:
                        prior = con.execute("SELECT id,name,sha256 FROM lab_materials WHERE uploader=? AND client_id=?",
                                            (account,client_id)).fetchone()
                        if prior:
                            if (prior['name'],prior['sha256']) != (name,h):
                                raise Fault(409,'client_conflict','同一提交标识对应了不同资料。')
                            unlink_upload(mid,directory)
                            con.execute('DELETE FROM lab_material_upload_pending WHERE id=?',(mid,))
                            return get_material(con,account,prior['id'])
                    con.execute("INSERT INTO lab_materials(id,origin,relative_path,file_key,name,search_text,format,size,"
                                "date,sha256,uploader,client_id,state) VALUES(?,'upload',?,?,?,?,?,?,?,?,?,?,'ready')",
                                (mid,name,mid,name,normalize(name),file_format(name),length,db.stamp(),h,account,client_id))
                    con.execute('DELETE FROM lab_material_upload_pending WHERE id=?',(mid,))
                    return get_material(con,account,mid)
            except BaseException:
                with con:
                    if created:
                        unlink_upload(mid,directory)
                    con.execute('DELETE FROM lab_material_upload_pending WHERE id=?',(mid,))
                raise
    except OSError as error:
        if error.errno in (errno.ENOSPC,errno.EDQUOT):
            raise Fault(507,'insufficient_storage','可用磁盘空间不足。') from None
        raise
    except sqlite3.OperationalError as error:
        if getattr(error,'sqlite_errorcode',None)==sqlite3.SQLITE_FULL:
            raise Fault(507,'insufficient_storage','可用磁盘空间不足。') from None
        raise


# The source is an operator-published, read-only tree of reviewable material.
# The staging utility restores display names from the handoff manifest before pointing here.
ARCHIVE_NAMESPACE = uuid.UUID('6ea8deaa-8490-46c4-80e8-d9522c7d5337')


def raise_walk_error(error):
    raise error


def archive_titles(root):
    # The release publisher puts the catalogue outside the directory served to testers.
    try:
        with open_beneath(root.parent, 'titles.json') as book:
            titles = json.loads(book.read().decode('utf-8-sig'))
    except FileNotFoundError:
        return {}
    if not isinstance(titles, dict):
        raise ValueError('titles.json must map relative paths to display titles')
    for path, title in titles.items():
        safe_parts(path)
        if not isinstance(title, str) or not title.strip() or any(unicodedata.category(c) == 'Cc' for c in title):
            raise ValueError(f'invalid display title for {path!r} in titles.json')
    return titles


def archive_entries(root):
    titles = archive_titles(root)
    root_fd = os.open(root,os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        for directory, dirs, files, dir_fd in os.fwalk('.',topdown=True,follow_symlinks=False,
                                                       dir_fd=root_fd,onerror=raise_walk_error):
            dirs[:] = sorted(name for name in dirs if not name.startswith('.'))
            for name in sorted(files):
                if name.startswith('.') or '\\' in name:
                    continue
                info = os.stat(name,dir_fd=dir_fd,follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    continue
                path = str(Path(directory,name))
                safe_parts(path)
                title = titles.pop(path, name)
                search = normalize(path) if title == name else normalize(path + '\n' + title)
                yield (str(uuid.uuid5(ARCHIVE_NAMESPACE,path)),path,title,search,file_format(name),
                       info.st_size,db.stamp(info.st_mtime))
        if titles:
            raise ValueError(f'titles.json references a missing material: {next(iter(titles))!r}')
    finally:
        os.close(root_fd)


def index_archive(con):
    root = archive_root()
    # Scanning and sorting tens of thousands of paths uses a temporary catalogue.
    # The application database only needs its write lock for the final set update.
    con.execute('DROP TABLE IF EXISTS temp.catalog_stage')
    con.execute('CREATE TEMP TABLE catalog_stage(id TEXT PRIMARY KEY,path TEXT NOT NULL,name TEXT NOT NULL,'
                'search TEXT NOT NULL,extension TEXT NOT NULL,size INTEGER NOT NULL,date TEXT NOT NULL)')
    try:
        with con:
            con.executemany('INSERT INTO catalog_stage VALUES(?,?,?,?,?,?,?)',archive_entries(root))
        with con:
            con.execute('BEGIN IMMEDIATE')
            if archive_root() != root:
                raise Fault(409,'archive_changed','扫描期间资料目录已切换，请重试索引。')
            con.execute("INSERT INTO lab_materials(id,origin,relative_path,file_key,name,search_text,format,size,date,state) "
                        "SELECT id,'archive',path,path,name,search,extension,size,date,'ready' FROM catalog_stage WHERE true "
                        "ON CONFLICT(id) DO UPDATE SET name=excluded.name,search_text=excluded.search_text,"
                        "size=excluded.size,date=excluded.date,state='ready' WHERE lab_materials.name!=excluded.name "
                        "OR lab_materials.search_text!=excluded.search_text OR lab_materials.size!=excluded.size "
                        "OR lab_materials.date!=excluded.date OR lab_materials.state!='ready'")
            gone = con.execute("UPDATE lab_materials SET state='missing' WHERE origin='archive' AND state='ready' AND "
                               "NOT EXISTS (SELECT 1 FROM catalog_stage s WHERE s.id=lab_materials.id)").rowcount
            count, size = con.execute('SELECT count(*),coalesce(sum(size),0) FROM catalog_stage').fetchone()
        return {'indexed':count,'bytes':size,'newly_missing':gone}
    finally:
        con.execute('DROP TABLE IF EXISTS temp.catalog_stage')


def main():
    parser = argparse.ArgumentParser(description='Index the curated read-only material corpus.')
    parser.add_argument('command',choices=['index','recover-uploads'])
    args = parser.parse_args()
    # Do not run account migrations when a catalogue refresh is requested.
    if not db.DB.is_file():
        parser.error('Initialize the application database before indexing materials.')
    with closing(db.conn()) as con:
        initialize(con)
        result = index_archive(con) if args.command=='index' else {'recovered':recover_uploads(con)}
        print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    main()
