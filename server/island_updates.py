"""Bounded Live Activity updates. Every stored token belongs to one live session."""
import base64
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time

import advisory
import storage
from storage import Fault

CONFIG = Path('/etc/example-app/apns.json')
KEY = Path('/etc/example-app/apns.p8')
HOSTS = {'sandbox': 'api.sandbox.push.apple.com', 'production': 'api.push.apple.com'}
SCHEMA = '''CREATE TABLE IF NOT EXISTS island_subscriptions (
    activity TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    session TEXT NOT NULL REFERENCES sessions(digest) ON DELETE CASCADE, token TEXT NOT NULL UNIQUE,
    environment TEXT NOT NULL, revision TEXT NOT NULL, profile_hash TEXT NOT NULL,
    expires INTEGER NOT NULL, windows TEXT NOT NULL, next_attempt INTEGER NOT NULL)'''
INIT = 'CREATE INDEX IF NOT EXISTS island_due ON island_subscriptions(next_attempt)'


def configuration():
    try:
        settings = json.loads(CONFIG.read_text())
        if (not KEY.is_file() or not os.access(KEY, os.R_OK) or settings.get('bundle_id') != 'com.guoxue.guigui'
            or not all(re.fullmatch('[A-Z0-9]{10}',settings.get(k,'')) for k in ('team_id','key_id'))):
            return None
        return settings
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def profile_hash(raw):
    return hashlib.sha256((raw or '').encode()).hexdigest()


def validate_windows(windows, profile, now, expiry):
    if not isinstance(windows, list) or len(windows) > 12:
        raise Fault(422, 'invalid_windows', '灵动岛更新时间范围有误。')
    result = []
    previous = None
    for item in windows:
        if not isinstance(item, dict):
            raise Fault(422, 'invalid_windows', '更新窗口格式有误。')
        at, until, native = item.get('at'), item.get('until'), item.get('analysis_input')
        if type(at) is not int or type(until) is not int or until <= at or (previous is not None and at < previous):
            raise Fault(422, 'invalid_windows', '更新时间须按顺序排列。')
        previous = until
        if until <= now or at >= expiry:
            continue
        if native is not None:
            if (not profile or profile.get('hour_known') is not True or not isinstance(native, dict)
                or native.get('schema') != 'core-yongshen-input-0.1' or native.get('input_origin') != 'external_pillars'
                or not profile.get('pillars') or native.get('pillars') != profile['pillars']
                or not isinstance(native.get('samples'),list) or len(native['samples'])>1):
                raise Fault(422,'invalid_island_chart','更新窗口的出生盘与档案不一致。')
            if native['samples']:
                try:
                    obs=datetime.datetime.fromisoformat(native['samples'][0]['at'].replace('Z','+00:00'))
                    if obs.tzinfo is None or not at<=obs.timestamp()<until:raise ValueError()
                except (TypeError, ValueError, KeyError, AttributeError):
                    raise Fault(422,'invalid_island_chart','流盘时点与窗口不一致。') from None
        result.append({'at':at,'until':min(until,expiry),'analysis_input':native,'wave':1-len(result)%2})
    return result


def register(con, account, body, session, session_expires):
    activity = body.get('activity_id')
    if not isinstance(activity,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',activity):
        raise Fault(422,'invalid_activity','灵动岛标识有误。')
    available = configuration() is not None
    now = int(time.time())
    with con:
        con.execute('BEGIN IMMEDIATE')
        con.execute(SCHEMA); con.execute(INIT)
        live=con.execute('SELECT a.profile FROM accounts a JOIN sessions s ON a.id=s.account WHERE a.id=? AND s.digest=? AND s.expires>?',(account,session,now)).fetchone()
        if not live: raise Fault(401,'session_expired','请重新登录。')
        old=con.execute('SELECT * FROM island_subscriptions WHERE activity=?',(activity,)).fetchone()
        if old and old['account']!=account:
            raise Fault(404,'activity_not_found','找不到这项灵动岛活动。')
        profile=json.loads(live['profile']) if live['profile'] else None
        if body.get('end') is not True:
            advisory.require_birth(profile)
        if body.get('end') is True or not available:
            con.execute('DELETE FROM island_subscriptions WHERE activity=? AND account=?',(activity,account))
            return {'ok': True, 'push_configured': available}
        token, env = body.get('token'), body.get('environment')
        if env not in HOSTS or not isinstance(token,str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}){16,256}',token):
            raise Fault(422,'invalid_token','灵动岛令牌或推送环境有误。')
        token = token.lower()
        if con.execute('SELECT 1 FROM island_subscriptions WHERE token=? AND activity<>?',(token,activity)).fetchone():
            raise Fault(409,'invalid_activity','请重新开启灵动岛。')
        expiry=min(now+8*3600,session_expires,old['expires'] if old else session_expires)
        windows=validate_windows(body.get('windows'),profile,now,expiry)
        con.execute('DELETE FROM island_subscriptions WHERE expires<=?',(now,))
        if not windows:
            con.execute('DELETE FROM island_subscriptions WHERE activity=? AND account=?',(activity,account))
            return {'ok':True,'push_configured':True}
        if not old and con.execute('SELECT count(*) FROM island_subscriptions WHERE account=?',(account,)).fetchone()[0]>=8:
            raise Fault(429,'too_many_activities','当前灵动岛活动数量过多。')
        con.execute('''INSERT INTO island_subscriptions VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(activity) DO UPDATE SET session=excluded.session,token=excluded.token,
            environment=excluded.environment,revision=excluded.revision,profile_hash=excluded.profile_hash,
            expires=excluded.expires,windows=excluded.windows,next_attempt=excluded.next_attempt''',
            (activity,account,session,token,env,secrets.token_hex(16),profile_hash(live['profile']),expiry,json.dumps(windows,ensure_ascii=False),max(now,windows[0]['at'])))
    return {'ok': True, 'push_configured': True}


def favorable(report):
    row = report.get('current') or {}
    if row.get('status')=='no_additional_need':return '无需额外辅助'
    if row.get('status')!='determined':return None
    groups=[]
    for group in row['alternatives']:
        elements=group['elements']; p=group['primary']; s=group['secondary']
        if not elements or any(e not in ('金','木','水','火','土') for e in elements):return None
        tags=[('主' if e in p else '辅' if e in s else '')+e for e in elements]
        groups.append('、'.join(tags))
    return ' 或 '.join(groups) or None


def payload(until, label, now, wave):
    state={'phase':'idle','validUntilEpoch':float(until),'wave':wave}
    if label:state['favorable']=label
    return {'aps':{'timestamp':int(now),'event':'update','stale-date':int(until),'content-state':state}}


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def jwt_signature(der):
    # P-256's DER signature is a short sequence of two positive signed integers.
    if len(der)<6 or der[0]!=0x30 or der[1]!=len(der)-2: raise ValueError('Invalid ES256 signature')
    cursor=2; output=b''
    for _ in range(2):
        if cursor+2>len(der) or der[cursor]!=2: raise ValueError('Invalid ES256 integer')
        n=der[cursor+1]; part=der[cursor+2:cursor+2+n]; cursor+=2+n
        if not 1<=n<=33 or len(part)!=n or part[0]&128:raise ValueError('Invalid ES256 integer')
        output+=int.from_bytes(part,'big').to_bytes(32,'big')
    if cursor!=len(der):raise ValueError('Invalid ES256 signature')
    return output


def provider_token(config, now):
    cache=storage.DB.parent/'island-provider.jwt'
    sig=[config['team_id'],config['key_id'],KEY.stat().st_mtime_ns]
    if cache.exists():
        try:
            prev=json.loads(cache.read_text())
            if prev['sig']==sig and 0<=now-prev['created']<45*60:return prev['jwt']
        except (KeyError, OSError, ValueError):pass
    h=b64(json.dumps({'alg':'ES256','kid':config['key_id']},separators=(',',':')).encode())
    c=b64(json.dumps({'iss':config['team_id'],'iat':int(now)},separators=(',',':')).encode())
    unsigned=h+'.'+c
    signed=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-sign',str(KEY)],input=unsigned.encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,check=True)
    jwt=unsigned+'.'+b64(jwt_signature(signed.stdout))
    with tempfile.NamedTemporaryFile('w',dir=cache.parent,delete=False) as out:
        json.dump({'sig':sig,'created':int(now),'jwt':jwt},out);temp=out.name
    os.replace(temp,cache)
    return jwt


def send(config, sub, data):
    token=provider_token(config,int(time.time()))
    # Put provider and device tokens on stdin. Process arguments and logs carry
    # neither. Native curl uses HTTP/2 and the OS trust store.
    headers=['authorization: bearer '+token,'apns-push-type: liveactivity','apns-topic: '+config['bundle_id']+'.push-type.liveactivity',
             'apns-priority: 5','apns-expiration: '+str(data['aps']['stale-date']),'content-type: application/json']
    cfg='url = '+json.dumps('https://'+HOSTS[sub['environment']]+'/3/device/'+sub['token'])+'\n'
    cfg+=''.join('header = '+json.dumps(h)+'\n' for h in headers)
    cfg+='data-binary = '+json.dumps(json.dumps(data,ensure_ascii=False,separators=(',',':')),ensure_ascii=False)+'\n'
    result=subprocess.run(['/usr/bin/curl','--disable','--silent','--http2','--proto','=https','--max-time','12','--write-out','\n%{http_code}','--config','-'],input=cfg.encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,check=True)
    body,code=result.stdout.rsplit(b'\n',1)
    try:reason=json.loads(body or b'{}').get('reason','')
    except (ValueError,TypeError):reason=''
    return int(code),reason


def run_worker(con, config, *, now=time.time, analyze=advisory.analyze, transport=send):
    ts=int(now());con.execute(SCHEMA);con.execute(INIT)
    with con:
        con.execute('DELETE FROM island_subscriptions WHERE expires<=? OR NOT EXISTS (SELECT 1 FROM sessions s WHERE s.digest=island_subscriptions.session AND s.expires>?)',(ts,ts))
        if not config:
            con.execute('DELETE FROM island_subscriptions')
            return
    active='''SELECT i.*,a.profile FROM island_subscriptions i JOIN accounts a ON a.id=i.account JOIN sessions s
              ON s.digest=i.session AND s.account=i.account WHERE i.expires>? AND s.expires>?'''
    due=con.execute(active+' AND i.next_attempt<=? ORDER BY i.next_attempt LIMIT 8',(ts,ts,ts)).fetchall()
    for sub in due:
        identity=(sub['activity'],sub['revision'])
        windows=json.loads(sub['windows']); ts=int(now()); pending=[w for w in windows if w['until']>ts]
        profile=json.loads(sub['profile']) if sub['profile'] else None
        if not pending or profile_hash(sub['profile'])!=sub['profile_hash'] or advisory.missing_birth_fields(profile):
            with con:con.execute('DELETE FROM island_subscriptions WHERE activity=? AND revision=?',identity)
            continue
        window=pending[0]; retry=False; unusable=False
        if window['at']<=ts:
            try:
                label=favorable(analyze(profile,window['analysis_input'])) if window['analysis_input'] else None
                send_at=int(now())
                fresh=con.execute(active+' AND i.activity=? AND i.revision=?',(send_at,send_at,*identity)).fetchone()
                if not fresh or profile_hash(fresh['profile'])!=sub['profile_hash']:continue
                if send_at<window['until']:
                    code,reason=transport(config,fresh,payload(window['until'],label,send_at,window['wave']))
                    unusable=code==410 or reason in ('BadDeviceToken','DeviceTokenNotForTopic','Unregistered')
                    retry=code!=200 and not unusable
            except (Fault,ValueError,OSError,subprocess.SubprocessError):retry=True
            if not retry:pending=pending[1:]
        with con:
            if not pending or unusable:
                con.execute('DELETE FROM island_subscriptions WHERE activity=? AND revision=?',identity)
            else:
                next_at=max(int(now())+90,pending[0]['at']) if retry else pending[0]['at']
                con.execute('UPDATE island_subscriptions SET windows=?,next_attempt=? WHERE activity=? AND revision=?',(json.dumps(pending,ensure_ascii=False),next_at,*identity))


if __name__=='__main__':
    os.umask(0o077)
    with (storage.DB.parent/'island-worker.lock').open('a') as lock, contextlib.closing(storage.conn()) as connection:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit(0)
        run_worker(connection,configuration())
