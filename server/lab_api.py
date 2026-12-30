"""HTTP interface for the model testing workspace at /guiguillm."""
import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote

import admin_chat
import dao_store
import dao_voice
import identity
import lab_birth
import lab_store
import learning_http
import materials
import material_works
import material_preview
import storage as db
from storage import Fault

ROOT = '/guiguillm'
API = ROOT + '/api/'
COOKIE = '__Secure-guigui_lab'
ASSETS = {
    **{ROOT + '/' + path: value for path, value in learning_http.ASSETS.items()},
    ROOT: ('lab.html', 'text/html'),
    ROOT + '/': ('lab.html', 'text/html'),
    ROOT + '/dao.js': ('dao.js', 'text/javascript'),
    ROOT + '/dao_voice.js': ('dao_voice.js', 'text/javascript'),
    ROOT + '/dao.css': ('dao.css', 'text/css'),
    ROOT + '/lab.js': ('lab.js', 'text/javascript'),
    ROOT + '/lab.css': ('lab.css', 'text/css'),
    ROOT + '/materials.js': ('materials.js', 'text/javascript'),
    ROOT + '/materials.css': ('materials.css', 'text/css'),
}
SID = r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
          "img-src 'self' data:; media-src 'self'; font-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


@dataclass
class Response:
    body: object
    content_type: str = 'application/json; charset=utf-8'
    headers: dict = field(default_factory=dict)
    # Inclusive byte interval, only for authenticated file downloads and native media.
    byte_range: tuple | None = None
    status: int = 200

    def send(self, handler):
        is_file = not isinstance(self.body, bytes)
        try:
            if is_file:
                length = self.body.seek(0, 2)
                self.body.seek(0)
            else:
                length = len(self.body)
            if self.byte_range is not None:
                start, end = self.byte_range
                self.body.seek(start)
                length = end - start + 1
            handler.send_response(self.status)
            headers = {'Content-Type': self.content_type, 'Content-Length': str(length),
                       'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
                       'Referrer-Policy': 'same-origin', 'X-Frame-Options': 'DENY',
                       'Content-Security-Policy': POLICY, **self.headers}
            for key, value in headers.items():
                handler.send_header(key, value)
            handler.end_headers()
            if self.byte_range is not None:
                remaining = length
                while remaining:
                    chunk = self.body.read(min(128 * 1024, remaining))
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
                    remaining -= len(chunk)
            elif is_file:
                shutil.copyfileobj(self.body, handler.wfile)
            else:
                handler.wfile.write(self.body)
        finally:
            if is_file:
                self.body.close()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def cookie(value, seconds):
    return f'{COOKIE}={value}; Path={ROOT}/; Max-Age={seconds}; Secure; HttpOnly; SameSite=Strict'


def require_method(verb, expected):
    if verb != expected:
        raise Fault(405, 'method_not_allowed', '该接口不支持此请求方式。')


def require_origin(headers):
    host = headers.get('Host')
    if not host or headers.get('Origin') != 'https://' + host:
        raise Fault(403, 'origin_denied', '请从模型调试后台提交。')


def list_options(query):
    try:
        fields = parse_qs(query, keep_blank_values=True, max_num_fields=2, errors='strict')
        if set(fields) - {'cursor', 'limit'} or any(len(x) != 1 for x in fields.values()):
            raise ValueError
        size = int(fields.get('limit', ['30'])[0])
        if not 1 <= size <= 100:
            raise ValueError
    except ValueError:
        raise Fault(400, 'invalid_query', '分页参数有误。') from None
    return {'cursor': fields.get('cursor', [None])[0], 'limit': size}


def material_query(query, allowed):
    try:
        fields = parse_qs(query, keep_blank_values=True, max_num_fields=len(allowed), errors='strict')
        if set(fields) - set(allowed) or any(len(vals) != 1 for vals in fields.values()):
            raise ValueError
        result = {key: val[0] for key, val in fields.items()}
        for key in ('limit', 'offset', 'page'):
            if key in result:
                result[key] = int(result[key])
                if not (0 if key == 'offset' else 1) <= result[key] <= (100 if key == 'limit' else 2**63-1):
                    raise ValueError
        return result
    except (UnicodeError, ValueError):
        raise Fault(400, 'invalid_query', '请核对搜索或分页参数。') from None


def material_bytes(handle, row, mime, disposition, requested_range):
    size = handle.seek(0, 2)
    handle.seek(0)
    headers = {'Accept-Ranges': 'bytes', 'Content-Security-Policy': "sandbox; default-src 'none'",
               'Content-Disposition': disposition + "; filename*=UTF-8''" + quote(row['name'], safe='')}
    if not requested_range:
        return Response(handle, mime, headers)
    match = re.fullmatch(r'bytes=(\d{0,19})-(\d{0,19})', requested_range.strip())
    if match and size and (match[1] or match[2]):
        if match[1]:
            start = int(match[1])
            end = min(size - 1, int(match[2])) if match[2] else size - 1
        else:
            start, end = max(0, size - int(match[2])), size - 1
        if start <= end < size:
            headers['Content-Range'] = f'bytes {start}-{end}/{size}'
            return Response(handle, mime, headers, (start, end), 206)
    handle.close()
    return Response(b'', headers={'Content-Range': f'bytes */{size}'}, status=416)


def material_route(handler, con, path, query, account, check_access):
    verb = handler.command
    if path == 'materials':
        require_method(verb, 'GET')
        return materials.list_materials(con, account, **material_query(query, ('q', 'limit', 'cursor')))
    if path == 'materials/works':
        require_method(verb, 'GET')
        options = material_query(query, ('q', 'kind', 'coverage', 'limit', 'cursor'))
        with con:
            con.execute('BEGIN')
            return material_works.list_works(con, **options)
    work = re.fullmatch(r'materials/works/([A-Za-z0-9_-]{1,128})', path)
    if work:
        require_method(verb, 'GET')
        material_query(query, ())
        return material_works.get_work(con, account, work[1])
    if path == 'materials/upload':
        require_method(verb, 'POST')
        if handler.headers.get_content_type() != 'application/octet-stream':
            raise Fault(415, 'invalid_content_type', '请提交原始文件内容。')
        length = handler.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,19}', length) or handler.headers.get('Transfer-Encoding'):
            raise Fault(411, 'length_required', '上传时需要提供文件大小。')
        try:
            name = unquote(handler.headers.get('X-Filename', ''), errors='strict')
        except UnicodeError:
            raise Fault(422, 'invalid_filename', '文件名编码无效。') from None
        return materials.upload(con, account, name, handler.rfile, int(length), check_access=check_access,
                                client_id=handler.headers.get('X-Client-Id'))
    match = re.fullmatch(r'materials/([A-Za-z0-9_-]{1,128})(?:/(rating|comments|preview|content|download))?', path)
    if not match:
        raise Fault(404, 'not_found', '未找到资料接口。')
    mid, action = match.groups()
    if action == 'rating':
        require_method(verb, 'PUT')
        return materials.rate_material(con, account, mid, handler.body().get('stars'))
    if action == 'comments':
        if verb == 'GET':
            return materials.get_comments(con, account, mid, **material_query(query, ('limit','cursor')))
        require_method(verb, 'POST')
        return materials.add_comment(con, account, mid, handler.body())
    require_method(verb, 'GET')
    if action is None:
        return materials.get_material(con, account, mid)
    options = material_query(query, ('page','offset') if action == 'preview' else ('page',))
    row, handle = materials.open_material(con, mid)
    sent = False
    try:
        if action == 'preview':
            return material_preview.describe(handle, row, API + 'materials/' + mid + '/content', **options)
        if action == 'content' and 'page' in options:
            image = material_preview.pdf_image(handle, row, options['page'])
            return Response(image, 'image/jpeg')
        mime = material_preview.inline_type(handle, row) if action == 'content' else 'application/octet-stream'
        if not mime:
            raise Fault(415, 'inline_unavailable', '此格式请使用资料预览。')
        response = material_bytes(handle, row, mime, 'inline' if action == 'content' else 'attachment',
                                  handler.headers.get('Range'))
        sent = True
        return response
    finally:
        if not sent:
            handle.close()


def export_sessions(con, account, sid, *, dao=False, all_users=True):
    store = dao_store if dao else lab_store
    def snapshot(key):
        if dao:
            return store.get_session(con, account, key, all_users=all_users, export=True)
        return store.get_session(con, account, key, all_users=all_users)

    # A single SQLite snapshot keeps annotation references and turns in sync across all pages.
    # Spool large downloads to disk, and release the DB snapshot before sending to the client.
    output = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
    try:
        stamp = db.stamp()
        output.write(b'{"schema_version":1,"exported_at":' + encoded(stamp) + b',"sessions":[')
        if sid:
            output.write(encoded(snapshot(sid)))
        else:
            cursor = None
            first = True
            while True:
                page = store.list_sessions(con, account, all_users=all_users, cursor=cursor, limit=100)
                for row in page['sessions']:
                    if not first:
                        output.write(b',')
                    first = False
                    output.write(encoded(snapshot(row['id'])))
                cursor = page['next_cursor']
                if not cursor:
                    break
        output.write(b']}')
        name = ('guigui-dao-' if dao else 'guigui-llm-') + (sid or 'all') + '-' + stamp[:10] + '.json'
        return Response(output, headers={'Content-Disposition': f'attachment; filename="{name}"'})
    except BaseException:
        output.close()
        raise


def dao_list(con, account, query, *, all_users=False):
    fields = material_query(query, ('mode', 'cursor', 'limit'))
    return dao_store.list_sessions(con, account, all_users=all_users, **fields)


def dao_route(handler, con, path, query, account, check_access, rate, model_capacity):
    verb = handler.command
    if path == 'dao/chart':
        require_method(verb, 'POST')
        return dao_store.preview(con, account, handler.body())
    if path == 'dao/voice':
        require_method(verb, 'POST')
        rate(('dao_voice', account))
        transcript = dao_voice.transcribe(handler)
        check_access(con)
        return transcript
    if path == 'dao/sessions':
        if verb == 'GET':
            return dao_list(con, account, query)
        require_method(verb, 'POST')
        return dao_store.create_session(con, account, handler.body())
    match = re.fullmatch(r'dao/sessions/(' + SID + r')(?:/(title|turns|export))?', path)
    if not match:
        raise Fault(404, 'not_found', '未找到论道接口。')
    sid, action = match.groups()
    if action in (None, 'export'):
        require_method(verb, 'GET')
        with con:
            con.execute('BEGIN')
            check_access(con)
            if action == 'export':
                return export_sessions(con, account, sid, dao=True, all_users=False)
            return dao_store.get_session(con, account, sid)
    require_method(verb, 'POST')
    body = handler.body()
    if action == 'title':
        return dao_store.update_title(con, account, sid, body)
    with model_capacity():
        return dao_store.send_turn(con, account, sid, body, check_access=check_access)


def admin_route(con, token, verb, path, query):
    require_method(verb, 'GET')
    dao = path.startswith('admin/dao/')
    if dao:
        path = path.replace('admin/dao/', 'admin/', 1)
    single = re.fullmatch(r'admin/sessions/(' + SID + r')(/export)?', path)
    export = path == 'admin/export' or bool(single and single[2])
    result = None
    try:
        with con:
            con.execute('BEGIN')
            actor = identity.require_admin(con, token, scope='lab')
            if export:
                result = export_sessions(con, actor, single[1] if single else None, dao=dao)
            elif dao and path == 'admin/sessions':
                result = dao_list(con, actor, query, all_users=True)
            elif dao and single:
                result = dao_store.get_session(con, actor, single[1], all_users=True)
            elif path == 'admin/sessions':
                result = lab_store.list_sessions(con, actor, all_users=True, **list_options(query))
            elif single:
                result = lab_store.get_session(con, actor, single[1], all_users=True)
            else:
                raise Fault(404, 'not_found', '未找到管理接口。')
        with con:
            con.execute('BEGIN IMMEDIATE')
            identity.require_admin(con, token, scope='lab')
            identity.audit(con, actor, None, ('dao_' if dao else 'lab_') + ('export' if export else 'read'))
        return result
    except BaseException:
        if isinstance(result, Response):
            result.body.close()
        raise


def route(handler, con, parts, *, rate, auth_capacity, model_capacity):
    verb = handler.command
    if parts.path in ASSETS:
        require_method(verb, 'GET')
        filename, content_type = ASSETS[parts.path]
        return Response(Path(__file__).with_name(filename).read_bytes(), content_type + '; charset=utf-8')
    if not parts.path.startswith(API):
        raise Fault(404, 'not_found', '未找到调试后台页面。')
    path = parts.path[len(API):]
    if verb != 'GET':
        require_origin(handler.headers)
    if path in ('login', 'register'):
        require_method(verb, 'POST')
        ip = admin_chat.source_ip(handler.client_address[0], handler.headers)
        rate(('identity', ip))
        credentials = handler.body()
        authenticate = identity.login if path == 'login' else identity.register
        with auth_capacity():
            session = authenticate(con, credentials, ip, scope='lab')
        properties = {'username': session['username'], 'role': session['role']}
        return Response(encoded({'user': properties}),
                        headers={'Set-Cookie': cookie(session['token'], db.SESSION_LIFETIMES['lab'])})

    token = handler.cookie_token(COOKIE)
    if path == 'logout':
        require_method(verb, 'POST')
        if token:
            with con:
                con.execute('DELETE FROM sessions WHERE digest=?', (db.session_digest(token, scope='lab'),))
        return Response(encoded({'ok': True}), headers={'Set-Cookie': cookie('', 0)})
    if not token:
        raise Fault(401, 'session_required', '请登录模型调试后台。')
    if path in ('learning', 'learning/probe'):
        admin = identity.require_admin(con, token, scope='lab')
        if verb == 'POST':
            rate(('learning', admin), limit=30)
        result = learning_http.route(path, verb, handler.body)
        identity.require_admin(con, token, scope='lab')
        return result
    if path.startswith('admin/'):
        return admin_route(con, token, verb, path, parts.query)

    def check_access(conn):
        return db.authenticate(conn, token, scope='lab')

    user = check_access(con)
    account = user['id']
    if path.startswith('dao/'):
        return dao_route(handler, con, path, parts.query, account, check_access, rate, model_capacity)
    if path == 'materials' or path.startswith('materials/'):
        return material_route(handler, con, path, parts.query, account, check_access)
    if path == 'me':
        require_method(verb, 'GET')
        return {'user': {'username': user['username'], 'role': user['role']}}
    if path == 'chart-options':
        require_method(verb, 'GET')
        return lab_birth.options(**material_query(parts.query, ('country',)))
    if path == 'sessions':
        if verb == 'GET':
            return lab_store.list_sessions(con, account, **list_options(parts.query))
        require_method(verb, 'POST')
        return lab_store.create_session(con, account, handler.body())
    comment = re.fullmatch(r'sessions/(' + SID + r')/comments/(' + SID + r')', path)
    if comment:
        require_method(verb, 'POST')
        return lab_store.update_comment(con, account, comment[1], comment[2], handler.body())
    match = re.fullmatch(r'sessions/(' + SID + r')(?:/(chart|turns|anchors|comments|title))?', path)
    if not match:
        raise Fault(404, 'not_found', '未找到测试会话接口。')
    sid, action = match.groups()
    if not action:
        require_method(verb, 'GET')
        with con:
            con.execute('BEGIN')
            check_access(con)
            return lab_store.get_session(con, account, sid)
    require_method(verb, 'PUT' if action == 'chart' else 'POST')
    body = handler.body()
    if action == 'turns':
        with model_capacity():
            return lab_store.send_turn(con, account, sid, body, check_access=check_access)
    fn = {'chart': lab_store.update_chart, 'title': lab_store.update_title,
          'anchors': lab_store.add_anchor, 'comments': lab_store.add_comment}[action]
    return fn(con, account, sid, body)
