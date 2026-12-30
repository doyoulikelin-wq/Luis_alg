"""Read-only HTML views of the guarded conversation and login reports."""
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, urlencode


ADMIN = '/guigui/api/v1/admin'
TURNS, LOGINS = ADMIN + '/chat', ADMIN + '/chat/logins'
FILTERS = ('account', 'from', 'to', 'limit')
LOCAL_ZONE = timezone(timedelta(hours=8))
PLACE = {'year': '年', 'month': '月', 'day': '日', 'hour': '时'}
ATTEMPT_STATUS = {'running': '处理中', 'completed': '已完成', 'failed': '失败',
                  'disconnected': '客户端断开', 'interrupted': '处理中断'}
CALL_PURPOSE = {'routing': '意图识别', 'answer': '回答', 'summary': '摘要'}
CALL_ISSUE = {'invalid_format': '输出格式错误', 'invalid_tool_call': '工具参数异常',
              'truncated': '输出被截断', 'refusal': '模型拒答或内容拦截'}
CSS = """
:root{color-scheme:light;--ink:#1c302d;--gray:#60726f;--line:#e2e9e6;--jade:#106650;--tint:#e8f4ee}
*{box-sizing:border-box}
body{margin:0;background:#f5f7f6;color:var(--ink);font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
a,button,summary{color:var(--jade);text-decoration:none;cursor:pointer}
button,input{font:inherit;border:0;background:none;padding:0;color:inherit}
button:hover,summary:hover,a:hover{color:#064b38}
:focus-visible{outline:3px solid #4d9b89;outline-offset:2px}
svg{vertical-align:-.18em;flex:none}
h1,h2,h3,h4,p,dl,dd{margin:0}
header{background:#fff;border-bottom:1px solid var(--line)}
.bar,main{max-width:1152px;margin:auto;padding:0 32px}
.bar,.brand,.tabs,.tabs a,.heading,.stats,.toolbar,.search,.segments,.pages,.name,.photo,.refine summary,.tools{display:flex;align-items:center}
.bar{height:68px;gap:44px}
.brand{font-size:18px;font-weight:650;gap:11px;letter-spacing:.05em;color:var(--ink)}
.seal{display:inline-grid;place-items:center;background:#155745;color:white;width:34px;height:36px;border-radius:10px 5px;box-shadow:inset 0 0 0 2px #155745,inset 0 0 0 3px #8db3a5;font:600 21px "Songti SC",serif}
.tabs{gap:30px;height:100%}
.tabs a{gap:7px;color:var(--gray);height:100%;border-bottom:3px solid transparent;padding-top:3px}
.tabs a[aria-current],.tabs a:hover{border-color:var(--jade);color:var(--jade);font-weight:600}
.signout{margin-left:auto;font-size:14px;color:var(--gray)}
.signout svg{margin-right:6px}
main{padding-bottom:60px}
.heading,.toolbar,.pages{justify-content:space-between;gap:14px}
.heading{margin:34px 0 22px}
.heading>div:first-child{min-width:0;overflow-wrap:anywhere}
h1{font-size:28px;line-height:1.4;letter-spacing:.025em;overflow-wrap:anywhere}
.stats{gap:12px;font-size:14px;color:var(--gray);margin-top:6px}
.stats b{font-weight:600;color:var(--ink)}
.stats span+span:before{content:"";display:inline-block;width:3px;height:3px;background:#95aaa1;border-radius:50%;margin:0 12px 4px 0}
.sub,.zone,.hint{color:var(--gray);font-size:13px}
.zone{white-space:nowrap;align-self:flex-end}
.zone svg{margin-right:5px}
.back{margin-top:24px;font-size:14px}
.back+.heading{margin-top:12px}
.panel,.signin{background:white;border:1px solid #dfe7e3;border-radius:16px;box-shadow:0 3px 10px #173c3006}
.toolbar{padding:17px 23px;font-size:14px;flex-wrap:wrap}
.segments{gap:3px;background:#f0f3f2;padding:4px;border-radius:10px}
.segments a{padding:5px 15px;font-weight:500;color:#556561;white-space:nowrap;border-radius:7px}
.segments a[aria-current]{background:white;color:var(--jade);font-weight:600;box-shadow:0 1px 4px #18393321}
.segments svg{margin-right:5px}
.tools,.search{gap:10px}
.search label{display:flex;align-items:center;gap:9px;border:1px solid #d6deda;border-radius:9px;padding:0 12px;height:39px;color:var(--gray)}
.search label:focus-within{border-color:#39846f;box-shadow:0 0 0 2px var(--tint)}
.search input{width:176px;outline:none;color:var(--ink);min-width:0}
input::placeholder{color:#73847e}
.primary{color:white;background:var(--jade);padding:0 18px;height:39px;border-radius:9px;white-space:nowrap;font-weight:550}
.primary:hover{background:#0b4e3d;color:white}
.refine{position:relative}
.refine summary{gap:6px;border:1px solid #d6deda;padding:0 13px;height:39px;border-radius:9px;color:#425753;list-style:none;white-space:nowrap}
summary::-webkit-details-marker{display:none}
.refine[open] summary,.refine.active summary,.refine summary:hover{background:var(--tint);border-color:#b9d6ca;color:var(--jade)}
.refine form{position:absolute;right:0;top:46px;z-index:3;background:white;box-shadow:0 8px 32px #16382c21;border-radius:14px;border:1px solid var(--line);width:min(320px,85vw);padding:20px}
.refine label,.signin label{display:block;margin-bottom:14px;font-weight:500}
.refine input,.signin input{display:block;margin:5px 0 0;width:100%;max-width:100%;min-width:0;background:#fff;border:1px solid #cad7d0;border-radius:8px;padding:8px 10px;min-height:40px}
.refine button{margin-right:15px}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{text-align:left;padding:15px 18px;overflow-wrap:anywhere}
tr>:first-child{padding-left:26px}
tr>:last-child{padding-right:26px}
th{font-size:13px;letter-spacing:.025em;color:#526661;background:#f5f8f7;padding-block:12px;font-weight:550;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
th[aria-sort]{color:var(--jade)}
th svg{margin-left:5px}
tbody:not(.turn) tr+tr,.turn+.turn{border-top:1px solid var(--line)}
.users tr,.logins tr{position:relative}
.users tbody tr:hover,.users tbody tr:focus-within,.logins tbody tr:hover{background:#f4faf7}
.users tbody:last-child tr:last-child td:first-child{border-radius:0 0 0 16px}
.users tbody:last-child tr:last-child td:last-child{border-radius:0 0 16px 0}
.users th:first-child{width:30%}
.users th:nth-last-child(2){width:25%}
.users th:last-child{width:12%}
.name{gap:13px;font-weight:600;color:var(--ink);width:fit-content}
.users .name:after{content:"";position:absolute;inset:0}
.avatar{display:grid;place-items:center;flex:none;border-radius:50%;width:36px;height:36px;color:#216551;background:#e3f2ea;font-weight:600;font-size:15px}
.v1{color:#525d87;background:#e9ecf8}.v2{color:#885729;background:#fbefdb}.v3{color:#30667b;background:#e1f0f5}.v4{color:#8a515d;background:#f8e8ec}
.users td{padding-block:14px}
.num{font-weight:600}
.photo{position:relative;gap:6px;padding:3px 9px;width:fit-content;background:var(--tint);border-radius:7px;font-size:14px;font-weight:600}
.photo:hover{background:#cee8da}
.dash{color:#a8b7b1}
.view{text-align:right;font-size:14px;color:var(--jade);white-space:nowrap}
.view svg{margin-left:4px}
time{font-size:14px;white-space:nowrap;color:#435854}
time span{margin-right:10px}
.pages{padding:18px 2px;font-size:14px;flex-wrap:wrap}
.pages a[rel]{margin-left:auto}
.empty{padding:64px 18px;text-align:center;color:var(--gray);border-top:1px solid var(--line)}
.turns th:first-child{width:17%}
.turns th:nth-child(2){width:32%}
.exchange td{vertical-align:top;padding-top:22px;padding-bottom:10px}
.exchange time{display:block;font-weight:600;font-size:16px;color:var(--ink)}
.exchange time span{display:block;font-weight:400;font-size:13px;color:var(--gray);margin:0 0 2px}
.thread{display:inline-block;margin-top:10px;font-size:13px}
.message p,.analysis p{white-space:pre-wrap;line-height:1.8}
.message.user{font-weight:550}
.mobile{display:none}
.thumb{display:block;width:fit-content;max-width:100%;margin-top:12px;font-size:13px;font-weight:400}
.thumb img{display:block;width:auto;max-width:100%;max-height:174px;border-radius:9px;border:1px solid var(--line);margin-bottom:6px}
.thumb:hover img{border-color:var(--jade)}
summary{list-style:none;width:fit-content;font-size:14px}
summary:not(.refine summary,.more summary):before{content:"";display:inline-block;width:6px;height:6px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(-45deg);margin:0 10px 2px 2px}
details[open]>summary:not(.refine summary,.more summary):before{transform:rotate(45deg)}
.analysis{margin-top:8px}
.more[open] .expand,.more:not([open]) .fold{display:none}
.more .preview{display:block;white-space:pre-wrap;color:var(--ink);font-size:15px;line-height:1.8;margin-bottom:8px}

.more[open]>p{margin-top:8px}
.analysis p{margin-top:8px;color:#425651}
.trace td{padding-block:0 17px} .trace>td>details>summary{padding:4px 0}
.trace summary{font-size:13px;color:#526e67}
.trace summary:hover,.trace details[open]>summary{color:var(--jade)}
.metadata,.attempt{background:#f6f8f7;border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:12px;font-size:14px}
.attempt h4{font-size:15px;color:var(--jade)}
dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px 20px}
.attempt dl,.attempt details,.attempt p,.chart{margin-top:14px}
dt{font-size:12px;color:var(--gray);margin-bottom:3px}
dd time{white-space:normal;font-size:inherit}
.chart{display:flex;gap:6px 17px;flex-wrap:wrap}
.chart strong{font-weight:550}
.model-call{display:grid;grid-template-columns:1fr 1fr 1.4fr;gap:3px 12px;padding-top:9px;margin-top:9px;border-top:1px solid var(--line);overflow-wrap:anywhere}
.model-call strong{font-weight:550}
.model-call small{display:block;font-size:inherit;color:#a13020}
.model-call span{color:var(--gray)}
.signin{max-width:410px;margin:9vh auto 0;padding:30px}
.signin h1{font-size:23px}
.hint{margin:8px 0 22px}
.signin button{width:100%;height:44px}
.error{color:#a13020;margin-bottom:14px}
@media(max-width:930px){
 .bar,main{padding-inline:20px}
 .users th:first-child{width:25%}.users th:nth-last-child(2){width:29%}
 .turns th:first-child{width:20%}
 th,td{padding-inline:10px}tr>:first-child{padding-left:18px}tr>:last-child{padding-right:18px}
 .toolbar{padding:14px 16px}
 .view span{display:none}
 .users th:last-child{width:6%}
}
@media(max-width:740px){
 .bar{height:57px;gap:18px}.bar,main{padding-inline:14px}
 .brand span+span,.tabs svg,.signout span,.zone span,.view,.users .sessions{display:none}
 .tabs{gap:18px;font-size:14px}.signout svg{margin:0;width:19px;height:19px}
 .heading{margin:24px 0 16px;gap:4px}.stats{gap:6px;font-size:13px}.stats span+span:before{margin-right:6px}
 h1{font-size:23px}.zone{font-size:12px}.zone svg{display:none}
 .panel{border-radius:13px}
 .toolbar{gap:12px;padding:13px 12px;position:relative}
 .tools{width:100%;justify-content:space-between;gap:7px}.tools.compact{width:auto}
 .segments a{padding:5px 10px;font-size:13px}
 .search{flex:1;gap:7px;min-width:0}.search label{min-width:0;padding:0 9px;flex:1}
 .search input{width:100%;font-size:16px}.search svg{display:none}
 .primary,.refine summary{padding-inline:10px}
 .refine{position:static}.refine form{right:10px;top:calc(100% - 8px);width:calc(100% - 20px)}
 th,td{font-size:14px;padding-inline:5px}th{font-size:12px;white-space:nowrap}
 tr>:first-child{padding-left:12px}tr>:last-child{padding-right:12px}
 .users th:first-child{width:38%}.users th:nth-last-child(2){width:30%}
 .users tr>:nth-last-child(2){text-align:right;padding-right:12px}
 .users tr>:nth-child(2),.users tr>:nth-child(4){text-align:center}
 .name{gap:6px}.avatar{width:29px;height:29px;font-size:13px}
 .photo{gap:3px;font-size:13px;padding:3px 6px;margin:auto}.photo svg{width:13px}
 time{white-space:normal;font-size:13px}time span{display:block;font-size:12px;margin:0}
 .mobile{display:block;font-size:12px;color:var(--gray);font-weight:400}
 .turns>thead{display:none}.turns,.turn,.exchange,.exchange td,.trace,.trace td{display:block}
 .turns .exchange td,.turns .trace td{padding:0}
 .turn{padding:16px}.exchange td:first-child,.exchange time{display:flex;gap:7px;align-items:center;font-size:13px}
 .exchange time span,.thread{margin:0}.thread{margin-left:auto}
 .message{margin-top:16px;font-size:15px}.message.user{background:#edf6f1;border-radius:10px;padding:12px 14px}
 .message .mobile{margin-bottom:5px;color:var(--jade);font-weight:600}.trace{margin-top:15px}
 dl{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.metadata,.attempt{padding:12px}
 .model-call{grid-template-columns:1fr}
 .signin{margin:6vh 14px;padding:22px}.logins td{font-size:13px}
}
@media(max-width:380px){.avatar,.zone svg,.users .photo svg{display:none}.stats{font-size:12px}}
"""
def html(value, fallback='未记录'):
    if value is None or value == '':
        value = fallback
    return escape(str(value), quote=True)


def login_page(error='', *, logins=False):
    notice = f'<p role="alert" class="error">{html(error)}</p>' if error else ''
    destination = '<input type="hidden" name="report" value="logins">' if logins else ''
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><title>管理员登录 · 癸癸管理</title><style>{CSS}</style></head>'
            f'<body><main class="signin"><h1>对话后台登录</h1>'
            f'<p class="hint">请使用癸癸 App 管理员账号登录。</p>'
            f'<form method="post" action="{ADMIN}/login">{destination}{notice}'
            '<label>手机号<input type="tel" name="phone" autocomplete="tel" required></label>'
            '<label>用户名<input type="text" name="username" autocomplete="username" '
            'autocapitalize="none" spellcheck="false" required></label>'
            '<label>密码<input type="password" name="password" autocomplete="current-password" required></label>'
            '<button class="primary" type="submit">登录</button></form></main></body></html>')


def timestamp(value, *, brief=False):
    if not isinstance(value, str) or not value:
        return '未记录'
    safe = html(value)
    try:
        parsed = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
        if parsed.utcoffset() is None:
            return safe
        local = parsed.astimezone(LOCAL_ZONE)
        digits = 'microseconds' if local.microsecond else 'seconds'
        full = local.isoformat(sep=" ", timespec=digits)
        label = f'<span>{local:%Y-%m-%d}</span>{local:%H:%M:%S}' if brief else full
        return f'<time datetime="{safe}" title="{full}">{label}</time>'
    except (ValueError, OverflowError):
        return safe


def filters(query, logins=False):
    keys = FILTERS if logins else (*FILTERS, 'conversation_id', 'q', 'images')
    values = {}
    for key in keys:
        value = query.get(key)
        if isinstance(value, (tuple, list)):
            value = value[0] if value else None
        if isinstance(value, (str, int)) and value != '':
            values[key] = str(value)
    return values


def link(path, params):
    suffix = '?' + urlencode(params) if params else ''
    return escape(path + suffix, quote=True)


def field(text, body):
    return '<div><dt>' + text + '</dt><dd>' + body + '</dd></div>'


def chart_line(title, pillars, names):
    if not isinstance(pillars, dict) or not any(pillars.get(key) for key in names):
        return '<div class="chart"><strong>' + title + '</strong><span class="sub">未记录</span></div>'
    values = ''.join(f'<span>{label} {html(pillars.get(key), "—")}</span>' for key, label in names.items())
    return '<div class="chart"><strong>' + title + '</strong>' + values + '</div>'


def chart_info(chart):
    if not isinstance(chart, dict):
        return '<p class="sub">本次命盘快照未记录。</p>'
    natal = chart.get('natal')
    submitted = chart.get('submitted_natal')
    lines = [chart_line('当时的本命', natal, PLACE)]
    if submitted is not None and submitted != natal:
        lines.append(chart_line('请求提交的本命', submitted, PLACE))
    lines.append(chart_line('请求提交的流盘', chart.get('flow'), {'luck': '大运', **PLACE}))
    if chart.get('observation_at'):
        lines.append('<p class="sub">流盘时刻 ' + timestamp(chart['observation_at']) + '</p>')
    if chart.get('hour_known') is False:
        lines.append('<p class="sub">出生时辰未知。</p>')
    return ''.join(lines)


def usage_info(usage):
    if not isinstance(usage, dict):
        return '<p class="sub">Token 用量未记录。</p>'
    status = usage.get('status')
    if status == 'no_calls':
        return '<p>本次未调用模型，消耗 0 token。</p>'
    if status == 'complete':
        total = '合计 ' + html(usage.get('total_tokens'))
    elif status == 'partial':
        total = '部分回执，已知合计 ' + html(usage.get('known_total_tokens'))
    else:
        total = '未取得完整回执'
    data = field('Token 用量', total)
    if status == 'complete':
        data += field('输入 token', html(usage.get('prompt_tokens')))
        data += field('输出 token', html(usage.get('completion_tokens')))
    if usage.get('call_count') is not None:
        data += field('已收到用量 / 模型调用', html(usage.get('reported_calls')) + ' / ' + html(usage['call_count']))
    result = ['<dl>', data, '</dl>']
    calls = usage.get('calls')
    if isinstance(calls, list) and calls:
        rows = []
        expanded = ''
        for number, call in enumerate(calls, 1):
            if not isinstance(call, dict):
                continue
            purpose = call.get('purpose')
            label = html(CALL_PURPOSE.get(purpose, purpose))
            issue = CALL_ISSUE.get(call.get('issue'))
            retry = call.get('format_retry') is True
            if issue or retry:
                expanded = ' open'
            if retry:
                label += ' · 自动重试'
            if issue:
                label += f'<small>{issue}</small>'
            tokens = ' · '.join(name + ' ' + html(call.get(key)) for name, key in (
                ('输入', 'prompt_tokens'), ('输出', 'completion_tokens'), ('合计', 'total_tokens')))
            rows.append(f'<div class="model-call"><strong>第 {number} 次 · {label}</strong>'
                        f'<span>{html(call.get("model"))}</span><span>{tokens} token</span></div>')
        if rows:
            result.extend((f'<details{expanded}><summary>模型调用明细</summary>', ''.join(rows), '</details>'))
    return ''.join(result)


def attempt_info(attempt, number):
    val = attempt.get('status')
    status = html(ATTEMPT_STATUS.get(val, val))
    details = (
        field('请求开始', timestamp(attempt.get('started_at'))) +
        field('请求结束', timestamp(attempt.get('finished_at'))) +
        field('响应耗时（毫秒）', html(attempt.get('response_ms'))) +
        field('本次会话登录时间', timestamp(attempt.get('login_at'))) +
        field('本次会话登录 IP', html(attempt.get('login_ip'))) +
        field('消息请求 IP', html(attempt.get('request_ip')))
    )
    if attempt.get('error_code'):
        details += field('错误代码', html(attempt['error_code']))
    return (f'<section class="attempt"><h4>第 {number} 次请求 · {status}</h4><dl>{details}</dl>' +
            chart_info(attempt.get('chart')) + usage_info(attempt.get('usage')) + '</section>')


ICONS = {
    'chat': 'M20 14a3 3 0 0 1-3 3H9l-6 4V6a3 3 0 0 1 3-3h11a3 3 0 0 1 3 3z M7 8h9M7 12h6',
    'log': 'M3 5v5h5M3.4 10a9 9 0 1 1 .8 6 M12 7v5l3 2',
    'exit': 'M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h5M15 7l5 5-5 5M9 12h11',
    'photo': 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2Z M3 17l5-5 4 4 4-5 5 6 M9 7a1.2 1.2 0 1 0 .01 0',
    'filter': 'M3 7h4m4 0h10M3 17h10m4 0h4M7 7a2 2 0 1 0 4 0a2 2 0 0 0-4 0M13 17a2 2 0 1 0 4 0a2 2 0 0 0-4 0',
    'search': 'M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0 M15 15l6 6',
    'down': 'M12 3v17m-6-6 6 6 6-6', 'right': 'M9 6l6 6-6 6', 'back': 'M20 12H4m6-6-6 6 6 6',
    'open': 'M9 5H4v15h15v-5M13 4h7v7M20 4 10 14',
    'clock': 'M21 12a9 9 0 1 1-18 0a9 9 0 0 1 18 0M12 7v5l3 2',
}


def icon(name, size=16):
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{ICONS[name]}"/></svg>')


def message(role, record, *, preview=False):
    speaker = '用户' if role == 'user' else '癸癸'
    if not isinstance(record, dict):
        return '<p class="sub">尚无已保存的' + speaker + '消息。</p>'
    text = record.get('content') or ''
    # Keep long answers readable without hiding the next question.
    body = f'<p>{html(text, "")}</p>'
    if preview and len(text) > 260:
        body = ('<details class="more"><summary><span class="expand">'
                f'<span class="preview">{html(text[:180])}…</span>展开全文 ↓</span>'
                f'<span class="fold">收起全文 ↑</span></summary>{body}</details>')
    if role == 'user' and record.get('image_id'):
        for image_id in record.get('image_ids') or [record['image_id']]:
            url = TURNS + '/images/' + quote(image_id, safe='')
            body += (f'<a class="thumb" href="{url}" target="_blank" rel="noopener noreferrer">'
                     f'<img src="{url}" alt="用户上传的图片" loading="lazy" decoding="async">'
                     f'查看大图 {icon("open", 14)}</a>')
    if record.get('detail'):
        body += f'<details class="analysis"><summary>详细分析</summary><p>{html(record["detail"])}</p></details>'
    return f'<div class="message {role}"><span class="mobile">{speaker}</span>{body}</div>'


def turn_card(turn, *, selected=False, preview=False):
    user, assistant = turn.get('user') or {}, turn.get('assistant')
    conversation = turn.get('conversation_id')
    title = html(turn.get('conversation_title'), '未命名会话')
    thread = ''
    if conversation and not selected:
        url = link(TURNS, {'account': turn['account'], 'conversation_id': conversation})
        thread = f'<a class="thread" href="{url}" title="{title}">同一会话 {icon("right", 13)}</a>'
    metadata = (field('会话名称', title) + field('会话 ID', html(conversation)) +
                field('消息标识', html(turn.get('client_id'))) +
                field('账号', html(turn.get('account'))) + field('提问时间', timestamp(user.get('at'))) +
                field('回复时间', timestamp((assistant or {}).get('at'))))
    records = turn.get('attempts') or []
    attempts = ''.join(attempt_info(a, n) for n, a in enumerate(records, 1) if isinstance(a, dict))
    if not attempts:
        attempts = '<p class="sub">此轮没有请求记录，无法还原当时命盘、登录 IP、token 用量或响应耗时。</p>'
    return (f'<tbody class="turn"><tr class="exchange"><td>{timestamp(user.get("at"), brief=True)}{thread}</td>'
            f'<td>{message("user", user)}</td><td>{message("assistant", assistant, preview=preview)}</td></tr>'
            '<tr class="trace"><td colspan="3"><details><summary>请求详情</summary>'
            f'<dl class="metadata">{metadata}</dl>{attempts}</details></td></tr></tbody>')


def account_row(row, values):
    name = row['account']
    initial = name[:1].upper() or '·'
    params = {'account': name, **{k: values[k] for k in ('from', 'to', 'limit') if k in values}}
    photo = '<span class="dash">—</span>'
    if row['images']:
        photo = (f'<a class="photo" href="{link(TURNS, dict(params, images=1))}" '
                 f'aria-label="查看{html(name)}的 {row["images"]} 张图片">{icon("photo")}{row["images"]}</a>')
    return (f'<tr><td><a class="name" href="{link(TURNS, params)}">'
            f'<span class="avatar v{ord(initial[0]) % 5}" aria-hidden="true">{html(initial)}</span>'
            f'<span>{html(name)}<span class="mobile">{row["conversations"]} 个会话</span></span></a></td>'
            f'<td class="num">{row["questions"]}</td><td class="sessions">{row["conversations"]}</td>'
            f'<td>{photo}</td><td>{timestamp(row["latest"], brief=True)}</td>'
            f'<td class="view" aria-hidden="true"><span>查看</span>{icon("right")}</td></tr>')


def hidden(values, exclude):
    return ''.join(f'<input type="hidden" name="{k}" value="{html(v)}">'
                   for k, v in values.items() if k not in exclude)


def toolbar(path, values, overview):
    logins = path == LOGINS
    tabs, search = '', ''
    if not logins:
        options = {k: v for k, v in values.items() if k != 'images'}
        current = ' aria-current="page"'
        first, second = ('全部用户', '有图用户') if overview else ('全部提问', '只看图片')
        only = 'images' in values
        tabs = (f'<div class="segments"><a href="{link(path, options)}"{"" if only else current}>{first}</a>'
                f'<a href="{link(path, dict(options, images=1))}"{current if only else ""}>'
                f'{icon("photo")}{second}</a></div>')
    if overview or logins:
        key = 'account' if logins else 'q'
        label = '输入完整用户名' if logins else '搜索用户名'
        search = (f'<form role="search" class="search" action="{path}">{hidden(values, {key})}'
                  f'<label>{icon("search", 18)}<input type="search" name="{key}" aria-label="{label}" '
                  f'placeholder="{label}" value="{html(values.get(key), "")}" maxlength="80"></label>'
                  '<button class="primary">查询</button></form>')
    active = any(k in values for k in ('from', 'to', 'limit'))
    scope = {k: v for k, v in values.items() if not logins and k in ('account', 'conversation_id')}
    reset = ''
    if active or 'q' in values or (logins and 'account' in values):
        reset = f'<a href="{link(path, scope)}">清除筛选</a>'
    dates = ''
    for key, label in (('from', '开始日期'), ('to', '结束日期')):
        value = values.get(key, '')
        kind = 'text' if 'T' in value else 'date'
        dates += f'<label>{label}<input type="{kind}" name="{key}" value="{html(value,"")}"></label>'
    thread = ''
    if overview:
        thread = '<label>定位会话<input name="conversation_id" maxlength="80" placeholder="输入会话 ID"></label>'
    extra = hidden(values, {'from', 'to', 'limit'})
    return (f'<div class="toolbar">{tabs}<div class="tools{"" if search else " compact"}">{search}'
            f'<details class="refine{" active" if active else ""}"><summary>{icon("filter")}筛选</summary>'
            f'<form action="{path}">{extra}{dates}{thread}<label>每页条数<input name="limit" type="number" '
            f'min="1" max="50" placeholder="20" value="{html(values.get("limit"), "")}"></label>'
            f'<button class="primary">应用筛选</button><a href="{link(path,scope)}">重置</a></form></details>'
            f'</div>{reset}</div>')


def page_shell(page, query, heading, content, *, logins=False, browser_session=False):
    values = filters(query, logins)
    path = LOGINS if logins else TURNS
    title = '登录记录' if logins else '对话记录'
    nav = ''.join(f'<a href="{href}"' + (' aria-current="page"' if href == path else '') +
                  f'>{icon(symbol, 18)}{label}</a>' for href, symbol, label in
                  ((TURNS, 'chat', '对话记录'), (link(LOGINS, filters(query, True)), 'log', '登录记录')))
    logout = (f'<form class="signout" method="post" action="{ADMIN}/logout">'
              f'<button type="submit" aria-label="退出登录">{icon("exit", 17)}<span>退出登录</span></button></form>'
              if browser_session else '')
    controls = []
    if query.get('cursor'):
        controls.append('<a href="' + link(path, values) + '">回到第一页</a>')
    if page.get('next_cursor') is not None:
        controls.append('<a rel="next" href="' + link(path, dict(values, cursor=page['next_cursor'])) + '">下一页 →</a>')
    if not browser_session and ('logins' in page or 'turns' in page) and 'images' not in values:
        json_path = ADMIN + ('/logins' if logins else '/turns')
        params = {k: v for k, v in values.items() if k != 'q'}
        cursor = query.get('cursor')
        if isinstance(cursor, (list, tuple)):
            cursor = cursor[0] if cursor else None
        if cursor:
            params['cursor'] = cursor
        controls.append(f'<a href="{link(json_path, params)}">本页 JSON</a>')
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><title>{title} · 癸癸管理</title><style>{CSS}</style></head>'
            f'<body><header><div class="bar"><a href="{TURNS}" class="brand"><span class="seal">癸</span>'
            f'<span>癸癸后台</span></a><nav class="tabs" aria-label="管理页面">{nav}</nav>{logout}</div></header>'
            f'<main>{heading}<section class="panel">{toolbar(path, values, "accounts" in page)}{content}</section>'
            f'<nav class="pages" aria-label="分页">{"".join(controls)}</nav></main></body></html>')


def heading(title, note=''):
    return (f'<div class="heading"><div><h1>{html(title)}</h1>{note}</div>'
            f'<div class="zone">{icon("clock")}北京时间</div></div>')


def render(page, query, *, browser_session=False):
    values = filters(query)
    if 'accounts' in page:
        total = page['totals']
        top = heading('对话用户', '<div class="stats">' + ''.join(
            f'<span><b>{total[key]:,}</b> {label}</span>' for key, label in
            (('accounts', '位用户'), ('questions', '条提问'), ('images', '张图片'))) + '</div>')
        rows = ''.join(account_row(row, values) for row in page['accounts'])
        table = ('<table class="users"><thead><tr><th>用户名</th><th>提问数</th><th class="sessions">会话数</th>'
                 '<th>图片</th><th aria-sort="descending" title="按最近一次提问时间排序">最近活跃'
                 f'{icon("down", 14)}</th><th class="view"></th></tr></thead><tbody>{rows}</tbody></table>')
        empty = '没有符合条件的用户。'
    else:
        turns = page['turns']
        selected = 'conversation_id' in values
        name = values.get('account') or (turns[0]['account'] if turns else '对话记录')
        back = f'<div class="back"><a href="{TURNS}">{icon("back")} 用户列表</a>'
        note = '按提问时间从新到旧排列'
        if selected:
            if turns or 'account' in values:
                back += f'　/　<a href="{link(TURNS, {"account": name})}">全部会话</a>'
            note = html(turns[0].get('conversation_title'), '未命名会话') if turns else '指定会话'
        top = back + '</div>' + heading(name, f'<p class="sub">{note}</p>')
        rows = ''.join(turn_card(row, selected=selected, preview=i > 0) for i, row in enumerate(turns))
        table = ('<table class="turns"><thead><tr><th aria-sort="descending">提问时间'
                 f'{icon("down",14)}</th><th>用户提问</th><th>癸癸回复</th></tr></thead>{rows}</table>')
        empty = '没有符合条件的对话记录。'
    return page_shell(page, query, top, table if rows else f'<p class="empty">{empty}</p>',
                      browser_session=browser_session)


def render_logins(page, query, *, browser_session=False):
    rows = ''.join('<tr><td>' + html(row.get('account')) + '</td><td>' + timestamp(row.get('at'), brief=True) +
                   '</td><td>' + html(row.get('ip')) + '</td></tr>' for row in page['logins'])
    table = ('<table class="logins"><thead><tr><th>账号</th><th>登录时间</th><th>登录 IP</th></tr></thead>'
             '<tbody>' + rows + '</tbody></table>') if rows else '<p class="empty">没有符合条件的登录记录。</p>'
    return page_shell(page, query, heading('登录记录'), table, logins=True, browser_session=browser_session)
