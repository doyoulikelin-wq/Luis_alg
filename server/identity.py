"""Account registration, migration and credential management for the Guigui archive."""
import argparse
import contextlib
import json
import re
import secrets
import sqlite3
import sys
import time
import unicodedata
import uuid
from urllib.parse import parse_qsl

import storage as db
from storage import Fault

OWNER = 'reserved-owner'
PRIVACY_VERSION = '2026-12-11'
DUMMY = db.digest(secrets.token_urlsafe(48))
SCHEMA = """
CREATE TABLE IF NOT EXISTS identity_accounts (
 account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
 username_key TEXT NOT NULL, phone TEXT,
 role TEXT NOT NULL CHECK (role IN ('user','admin')),
 status TEXT NOT NULL CHECK (status IN ('active','disabled','pending')),
 created_at TEXT, password_changed_at TEXT, activation_digest TEXT,
 privacy_version TEXT, consented_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS identity_names ON identity_accounts(username_key) WHERE status!='disabled';
CREATE INDEX IF NOT EXISTS identity_all_names ON identity_accounts(username_key);
CREATE UNIQUE INDEX IF NOT EXISTS identity_phones ON identity_accounts(phone) WHERE phone IS NOT NULL;
CREATE INDEX IF NOT EXISTS identity_role_status ON identity_accounts(role,status);
CREATE TABLE IF NOT EXISTS identity_direct_owners (
 account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS identity_needs_password (
 account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS identity_recovery_requests (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
 account TEXT REFERENCES accounts(id) ON DELETE CASCADE,
 submitted_name TEXT NOT NULL, submitted_key TEXT NOT NULL, submitted_phone TEXT NOT NULL,
 message TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','resolved','dismissed')),
 created_at TEXT NOT NULL, resolved_at TEXT, handler TEXT REFERENCES accounts(id) ON DELETE SET NULL);
CREATE UNIQUE INDEX IF NOT EXISTS recovery_deduplicate ON identity_recovery_requests(
 submitted_key,submitted_phone,message,coalesce(account,'')) WHERE status='pending';
CREATE INDEX IF NOT EXISTS recovery_sender_date ON identity_recovery_requests(submitted_key,submitted_phone,created_at);
CREATE INDEX IF NOT EXISTS recovery_account_date ON identity_recovery_requests(account,created_at);
CREATE INDEX IF NOT EXISTS recovery_queue ON identity_recovery_requests(status,seq);
CREATE TABLE IF NOT EXISTS identity_audit (
 id INTEGER PRIMARY KEY, actor TEXT REFERENCES accounts(id) ON DELETE SET NULL,
 target TEXT REFERENCES accounts(id) ON DELETE SET NULL, action TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS identity_audit_actor ON identity_audit(actor,id);
"""

def initialize(con):
    con.executescript(SCHEMA)
    with con:
        con.execute('BEGIN IMMEDIATE')
        if 'guide_completed' not in {row['name'] for row in con.execute('PRAGMA table_info(accounts)')}:
            con.execute('ALTER TABLE accounts ADD COLUMN guide_completed INTEGER NOT NULL DEFAULT 0 '
                        'CHECK(guide_completed IN (0,1))')
        missing = con.execute('SELECT id,username FROM accounts a WHERE NOT EXISTS '
                              '(SELECT 1 FROM identity_accounts i WHERE i.account=a.id)').fetchall()
        for row in missing:
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','disabled')",
                        (row['id'], name_key(row['username'])))
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='identity_resets'").fetchone():
            # v13 issuing a code had already invalidated these users' old passwords.
            con.execute('INSERT OR IGNORE INTO identity_needs_password SELECT account FROM identity_resets')
            con.execute('DROP TABLE identity_resets')
        con.execute("UPDATE identity_accounts SET status='pending',activation_digest=NULL "
                    "WHERE role='admin' AND status IN ('active','pending') "
                    "AND account NOT IN (SELECT account FROM identity_direct_owners)")
        # This also cascades to the push subscriptions belonging to legacy sessions.
        con.execute("DELETE FROM sessions WHERE account IN (SELECT account FROM identity_accounts WHERE status!='active')")


def name_key(value):
    return unicodedata.normalize('NFKC', value).casefold()


def username(body):
    value = body.get('username')
    if isinstance(value, str):
        value = unicodedata.normalize('NFKC', value.strip())
        if re.fullmatch(r'[\w.\-]{2,32}', value) and any(c.isalnum() for c in value):
            return value
    raise Fault(422, 'invalid_username', '用户名需为 2 至 32 个字，可使用中文、字母、数字、点、下划线或短横线。')


def phone(body):
    value = body.get('phone')
    if isinstance(value, str):
        value = re.sub(r'[ ()-]', '', unicodedata.normalize('NFKC', value.strip()))
        if re.fullmatch(r'1[3-9][0-9]{9}', value):
            value = '+86' + value
        if re.fullmatch(r'\+[1-9][0-9]{7,14}', value):
            if not value.startswith('+86') or re.fullmatch(r'\+861[3-9][0-9]{9}', value):
                return value
    raise Fault(422, 'invalid_phone', '请填写 11 位大陆手机号，其他地区手机号请加国家或地区代码。')


def new_password(body, key, admin=False):
    value = body.get(key)
    minimum = 12 if admin else 8
    if not isinstance(value,str) or not minimum <= len(value) <= 128 or value.isspace():
        raise Fault(422, 'weak_password', f'请设置 {minimum} 至 128 个字符的密码。')
    return value


def supplied(body, key):
    value = body.get(key)
    return value if isinstance(value, str) and 0 < len(value) <= 256 else ''


def public(row):
    return {k:row[k] for k in ('username','phone','role')}


def audit(con, actor, target, action):
    con.execute('INSERT INTO identity_audit(actor,target,action,at) VALUES(?,?,?,?)',
                (actor,target,action,db.stamp()))


def require_admin(con, token, *, scope='app'):
    person = db.authenticate(con, token, scope=scope)
    if person['role'] != 'admin':
        raise Fault(403, 'admin_only', '只有管理员可以使用此功能。')
    return person['id']


def issue(con, account, ip, *, scope='app'):
    row = con.execute("SELECT a.username,i.phone,i.role FROM accounts a JOIN identity_accounts i ON i.account=a.id "
                      "WHERE i.account=? AND i.status='active'",(account,)).fetchone()
    if row is None:
        raise Fault(401, 'invalid_login','登录信息有误，请重新输入。')
    if scope == 'report' and row['role'] != 'admin':
        raise Fault(403, 'admin_only', '此账号没有查看对话后台的权限。')
    token = secrets.token_urlsafe(32)
    digest = db.session_digest(token, scope=scope)
    now = int(time.time()); expires = now + db.SESSION_LIFETIMES[scope]
    con.execute('DELETE FROM sessions WHERE expires<=?', (now,))
    con.execute('INSERT INTO sessions VALUES(?,?,?)',(digest,account,expires))
    if scope == 'lab':
        audit(con, account, None, 'lab_login')
    else:
        con.execute('INSERT INTO chat_logins(account,session_digest,at,ip) VALUES(?,?,?,?)',
                    (account,digest,db.stamp(now),ip))
    return {**public(row),'token':token,'expires_at':db.stamp(expires)}


def unavailable():
    return Fault(409, 'identity_in_use', '该用户名或手机号暂不可用。')


def register(con, body, ip, *, scope='app'):
    name = username(body); key = name_key(name); number = phone(body)
    if key == OWNER:
        raise unavailable()
    legacy_notice='consent' in body or 'privacy_version' in body
    if legacy_notice and (body.get('consent') is not True or body.get('privacy_version')!=PRIVACY_VERSION):
        raise Fault(422,'consent_required','请核对注册信息。')
    password_hash = db.digest(new_password(body,'password'))
    account = str(uuid.uuid4()); now = db.stamp()
    try:
        with con:
            con.execute('BEGIN IMMEDIATE')
            if con.execute('SELECT 1 FROM identity_accounts WHERE username_key=?', (key,)).fetchone():
                raise unavailable()
            con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)',(account,name,password_hash))
            con.execute("INSERT INTO identity_accounts(account,username_key,phone,role,status,created_at,password_changed_at,"
                        "privacy_version,consented_at) VALUES(?,?,?,'user','active',?,?,?,?)",
                        (account,key,number,now,now,PRIVACY_VERSION if legacy_notice else None,now if legacy_notice else None))
            if not legacy_notice:
                from user_insights import enable_current_default
                enable_current_default(con,account)
            return issue(con,account,ip,scope=scope)
    except sqlite3.IntegrityError:
        raise unavailable() from None


def login(con, body, ip, *, scope='app'):
    invalid = Fault(401,'invalid_login','手机号、用户名或密码不正确，或账号已停用。')
    try:
        key = name_key(username(body)); number = phone(body)
    except Fault:
        raise invalid from None
    row = con.execute("SELECT a.id,a.password_digest FROM accounts a JOIN identity_accounts i ON a.id=i.account "
                      "WHERE i.username_key=? AND i.phone=? AND i.status='active'",(key,number)).fetchone()
    if not db.matches(supplied(body,'password'), row['password_digest'] if row else DUMMY) or not row:
        raise invalid
    with con:
        con.execute('BEGIN IMMEDIATE')
        fresh = con.execute("SELECT a.password_digest FROM accounts a JOIN identity_accounts i ON i.account=a.id "
                            "WHERE i.account=? AND i.username_key=? AND i.phone=? AND i.status='active'",
                            (row['id'],key,number)).fetchone()
        if not fresh or row['password_digest'] != fresh['password_digest']:
            raise invalid
        return issue(con,row['id'],ip,scope=scope)


def set_owner(con, body):
    """Local operator action. Never adopt an unprivileged identity by matching a name or phone."""
    name=username(body); key=name_key(name); number=phone(body)
    password=supplied(body,'password')
    if not 6 <= len(password) <= 128 or password.isspace():
        raise Fault(422,'weak_password','请核对服务器提供的管理员密码。')
    with con:
        con.execute('BEGIN IMMEDIATE')
        owners=con.execute("SELECT a.id,a.username,a.password_digest,i.phone,i.status,i.username_key,"
                           "d.account AS direct FROM accounts a JOIN identity_accounts i ON i.account=a.id "
                           "LEFT JOIN identity_direct_owners d ON d.account=a.id "
                           "WHERE i.role='admin' AND i.status IN ('active','pending')").fetchall()
        if len(owners)>1:
            raise Fault(409,'owner_conflict','当前存在多个管理员，请在服务器核对。')
        owner=owners[0] if owners else None
        account=owner['id'] if owner else str(uuid.uuid4())
        conflict=con.execute('SELECT 1 FROM identity_accounts WHERE account<>? AND '
                             '(phone=? OR (username_key=? AND (status<>? OR ?=0))) LIMIT 1',
                             (account,number,key,'disabled',int(bool(owner and owner['username_key']==key)))).fetchone()
        if conflict or con.execute('SELECT 1 FROM accounts WHERE id<>? AND username=?',(account,name)).fetchone():
            raise unavailable()
        if (owner and owner['direct'] and owner['status']=='active' and owner['username']==name and
                owner['phone']==number and db.matches(password,owner['password_digest'])):
            return False
        password_hash=db.digest(password); now=db.stamp()
        if owner:
            con.execute('UPDATE accounts SET username=? WHERE id=?',(name,account))
            con.execute("UPDATE identity_accounts SET username_key=?,phone=?,status='active',activation_digest=NULL "
                        "WHERE account=?",(key,number,account))
            set_password(con,account,password_hash)
        else:
            con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)',(account,name,password_hash))
            con.execute("INSERT INTO identity_accounts(account,username_key,phone,role,status,created_at,password_changed_at) "
                        "VALUES(?,?,?,'admin','active',?,?)",(account,key,number,now,now))
        con.execute('INSERT OR IGNORE INTO identity_direct_owners VALUES(?)',(account,))
        audit(con,None,account,'owner_configured')
        return True


def change_password(con, token, user, body):
    old = supplied(body,'old_password'); new = new_password(body,'new_password',admin=user['role']=='admin')
    if not db.matches(old,user['password_digest']):
        raise Fault(403,'wrong_password','原密码不正确。')
    if old == new:
        raise Fault(422,'weak_password','请设置一个与原密码不同的新密码。')
    new_hash = db.digest(new)
    with con:
        con.execute('BEGIN IMMEDIATE')
        current = db.authenticate(con,token)
        if user['password_digest'] != current['password_digest']:
            raise Fault(409,'password_changed','请用新密码重新登录。')
        set_password(con,user['id'],new_hash)
        audit(con,user['id'],user['id'],'password_changed')
    return {'ok':True}


def set_password(con, account, password_hash):
    con.execute('UPDATE accounts SET password_digest=? WHERE id=?',(password_hash,account))
    con.execute('UPDATE identity_accounts SET password_changed_at=? WHERE account=?',(db.stamp(),account))
    con.execute('DELETE FROM sessions WHERE account=?',(account,))
    con.execute('DELETE FROM identity_needs_password WHERE account=?',(account,))


def request_recovery(con, body, ip):
    message=body.get('message')
    if not isinstance(message,str) or not 1<=len(message.strip())<=500:
        raise Fault(422,'invalid_message','请填写 1 至 500 字的留言。')
    receipt={'ok':True}
    try:
        name=username(body); key=name_key(name); number=phone(body)
    except Fault:
        raise Fault(422,'invalid_contact','请填写格式正确的用户名和手机号。') from None
    with con:
        con.execute('BEGIN IMMEDIATE')
        # Preserve distinct notes even when a user mistypes an otherwise valid name or phone.
        account=con.execute("SELECT account FROM identity_accounts WHERE username_key=? AND phone=? "
                            "AND role='user' AND status='active'",(key,number)).fetchone()
        recent=con.execute('SELECT count(*) FROM identity_recovery_requests WHERE submitted_key=? AND submitted_phone=? '
                           'AND created_at>=?',(key,number,db.stamp(time.time()-86400))).fetchone()[0]
        if recent<5:
            con.execute("""INSERT INTO identity_recovery_requests(id,account,submitted_name,submitted_key,submitted_phone,
                         message,status,created_at) VALUES(?,?,?,?,?,?,'pending',?) ON CONFLICT DO NOTHING""",
                        (str(uuid.uuid4()),account[0] if account else None,name,key,number,message.strip(),db.stamp()))
    return receipt


def recovery_inbox(con, token, query):
    with con:
        con.execute('BEGIN IMMEDIATE')
        actor=require_admin(con,token)
        try:
            pairs=parse_qsl(query,keep_blank_values=True,strict_parsing=True,max_num_fields=3)
            args=dict(pairs)
            if len(args)!=len(pairs) or set(args)-{'status','cursor','limit'}:
                raise ValueError()
            status=args.get('status','pending')
            if status not in ('pending','resolved'):
                raise ValueError()
            limit=int(args.get('limit','30')); cursor=int(args.get('cursor',2**63-1))
            if not 1<=limit<=50 or not 1<=cursor<=2**63-1:
                raise ValueError()
        except (ValueError,TypeError):
            raise Fault(400,'invalid_filters','请核对申请状态和分页参数。') from None
        comparison="r.status='pending'" if status=='pending' else "r.status IN ('resolved','dismissed')"
        rows=con.execute("""SELECT r.seq,r.id,r.account AS account_id,
                         coalesce(a.username,r.submitted_name) AS username,r.submitted_phone AS phone,r.message,r.status,
                         r.created_at,r.resolved_at,r.resolved_at AS handled_at FROM identity_recovery_requests r
                         LEFT JOIN accounts a ON a.id=r.account WHERE """
                         +comparison+" AND r.seq<? ORDER BY r.seq DESC LIMIT ?",(cursor,limit+1)).fetchall()
        items=[{k:r[k] for k in r.keys() if k!='seq'} for r in rows[:limit]]
        pending=con.execute("SELECT count(*) FROM identity_recovery_requests WHERE status='pending'").fetchone()[0]
        audit(con,actor,None,'recovery_inbox_'+status)
        return {'items':items,'next_cursor':str(rows[limit-1]['seq']) if len(rows)>limit else None,'pending_count':pending}


def reset_user(con, token, body, *, account=None, request=None, dismiss=False):
    with con:
        con.execute('BEGIN IMMEDIATE')
        actor=require_admin(con,token)
        if request:
            row=con.execute('SELECT account,status FROM identity_recovery_requests WHERE id=?',(request,)).fetchone()
            if not row:
                raise Fault(404,'request_missing','这条申请不存在。')
            if row['status']!='pending':
                raise Fault(409,'request_closed','这条申请已处理，请刷新。')
            account=row['account']
            if dismiss:
                con.execute("UPDATE identity_recovery_requests SET status='dismissed',resolved_at=?,handler=? WHERE id=?",
                            (db.stamp(),actor,request))
                audit(con,actor,account,'recovery_dismissed')
                return {'ok':True}
            if not account:
                raise Fault(409,'account_unmatched','这条留言尚未匹配到普通账号，无法重设密码。')
        person=con.execute('SELECT role,status FROM identity_accounts WHERE account=?',(account,)).fetchone()
        if not person:
            raise Fault(404,'not_found','账号不存在。')
        if person['role']!='user' or person['status']!='active':
            raise Fault(403,'reset_unavailable','仅能处理已启用的普通账号。')
        password=new_password(body,'new_password')
        current=con.execute('SELECT password_digest FROM accounts WHERE id=?',(account,)).fetchone()[0]
        if db.matches(password,current):
            raise Fault(422,'weak_password','新密码需与当前密码不同。')
        set_password(con,account,db.digest(password))
        con.execute("UPDATE identity_recovery_requests SET status='resolved',resolved_at=?,handler=? "
                    "WHERE account=? AND status='pending'",(db.stamp(),actor,account))
        audit(con,actor,account,'recovery_resolved' if request else 'admin_password_changed')
        return {'ok':True}


def delete_account(con, token, user, body):
    if user['role'] == 'admin':
        raise Fault(403,'owner_required','管理员账号需由服务器所有者维护。')
    if not db.matches(supplied(body,'password'),user['password_digest']):
        raise Fault(403,'wrong_password','密码不正确。')
    with con:
        con.execute('BEGIN IMMEDIATE')
        current = db.authenticate(con,token)
        if current['password_digest'] != user['password_digest']:
            raise Fault(409,'password_changed','账号信息已更新，请重新登录。')
        con.execute('DELETE FROM accounts WHERE id=?',(current['id'],))
    return {'ok':True}


def facts(con):
    result = {str(row[0])+'/'+str(row[1]):row[2] for row in con.execute(
        'SELECT role,status,count(*) FROM identity_accounts GROUP BY role,status')}
    result['unclassified'] = con.execute('SELECT count(*) FROM accounts a WHERE NOT EXISTS '
                                         '(SELECT 1 FROM identity_accounts i WHERE i.account=a.id)').fetchone()[0]
    result['inactive_sessions'] = con.execute("SELECT count(*) FROM sessions s LEFT JOIN identity_accounts i ON i.account=s.account "
                                             "WHERE i.status IS NULL OR i.status!='active'").fetchone()[0]
    result['foreign_key_errors'] = len(con.execute('PRAGMA foreign_key_check').fetchall())
    return result


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['set-owner','facts'])
    args=parser.parse_args()
    if args.action=='set-owner':
        db.initialize()
        try:
            payload=json.load(sys.stdin)
            if not isinstance(payload,dict):
                raise ValueError()
            with contextlib.closing(db.conn()) as connection:
                print('configured' if set_owner(connection,payload) else 'already configured')
        except (ValueError,Fault,sqlite3.IntegrityError):
            raise SystemExit('Owner configuration rejected; verify the private input and account ownership.') from None
    else:
        with contextlib.closing(db.conn()) as connection:
            print(json.dumps(facts(connection),sort_keys=True))
