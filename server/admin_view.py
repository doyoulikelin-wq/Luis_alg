"""Read-only HTML views of the guarded conversation and login reports."""
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode


ADMIN = '/guigui/api/v1/admin'
TURNS, LOGINS = ADMIN + '/chat', ADMIN + '/chat/logins'
FILTERS = ('account', 'conversation_id', 'from', 'to', 'limit')
LOCAL_ZONE = timezone(timedelta(hours=8))
PLACE = {'year': '年', 'month': '月', 'day': '日', 'hour': '时'}
ATTEMPT_STATUS = {'running': '处理中', 'completed': '已完成', 'failed': '失败',
                  'disconnected': '客户端断开', 'interrupted': '处理中断'}
CSS = """
:root {color-scheme:light;--ink:#1b2927;--muted:#455e57;--line:#c8d6ce;--green:#165940}
* {box-sizing:border-box}
body {margin:0;background:#f5f7f4;color:var(--ink);font:16px/1.6 system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
main {max-width:1140px;margin:auto;padding:24px clamp(14px,4vw,56px) 56px}
header,nav,.links,.meta {display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 20px}
header {justify-content:space-between;margin-bottom:20px}
h1,h2,h3,h4,p,dl,dd {margin:0} h1 {font-size:1.6rem} h2,h3 {font-size:1.05rem} h4 {font-size:.95rem}
a {color:var(--green);text-underline-offset:.2em} nav a[aria-current=page] {font-weight:700}
form,.card,.tablewrap {background:white;border:1px solid var(--line);border-radius:8px}
form {padding:14px;display:flex;flex-wrap:wrap;align-items:end;gap:10px 14px}
label {display:flex;flex-direction:column;gap:3px;color:var(--muted);font-size:.85rem}
input,button {font:inherit;color:var(--ink);border-radius:4px;padding:.35rem .55rem}
input {border:1px solid #84998e;max-width:100%;width:11rem} input[type=number] {width:6rem}
button {border:1px solid var(--green);background:var(--green);color:white;cursor:pointer;font-weight:600}
.signin {max-width:28rem;margin:clamp(1rem,9vh,6rem) auto}
.signin form {display:grid;gap:1rem;padding:clamp(16px,4vw,28px)}
.signin input {width:100%;font-size:1rem}
.signin button {justify-self:start}
.error {color:#922e23}
.signout {padding:0;border:0;background:transparent}
.signout button {background:transparent;color:var(--green);font-size:.9rem}
.hint,.meta,dt,.sub {color:var(--muted);font-size:.85rem}
.hint {margin:8px 0 16px} .links {padding:10px 0}
.card {margin:12px 0;padding:16px;overflow-wrap:anywhere}
.message {margin:12px 0;border-left:3px solid #82998c;padding-left:12px}
.message p {white-space:pre-wrap;unicode-bidi:plaintext}
.message.assistant {border-color:#267653}
.message details>p {margin-top:8px;padding:12px 14px;border:1px solid #9fb4a9;border-radius:12px;background:#f5f7f4}
.attempt {border-top:1px solid var(--line);padding:10px 0 0;margin:10px 0 0}
dl {display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:5px 16px;margin:6px 0}
dd,code,time {font-variant-numeric:tabular-nums} code {overflow-wrap:anywhere}
.chart {display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 14px}
details {margin-top:6px} summary {color:var(--green);cursor:pointer}
.tablewrap {overflow:auto;margin-top:10px} table {width:100%;border-collapse:collapse}
th,td {text-align:left;padding:7px 12px;vertical-align:top;overflow-wrap:anywhere}
th {color:var(--muted);font-weight:600} tr+tr,tbody tr:first-child {border-top:1px solid var(--line)}
:focus-visible {outline:3px solid #1c7465;outline-offset:2px}
@media(max-width:600px) {main {padding-top:14px}.card {padding:12px} form label {flex:1 1 40%} input {width:100%}}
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
            '<button type="submit">登录</button></form></main></body></html>')


def timestamp(value):
    if not isinstance(value, str) or not value:
        return '未记录'
    safe = html(value)
    try:
        parsed = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
        if parsed.utcoffset() is None:
            return safe
        local = parsed.astimezone(LOCAL_ZONE)
        digits = 'microseconds' if local.microsecond else 'seconds'
        return f'<time datetime="{safe}" title="{safe}">{html(local.isoformat(sep=" ", timespec=digits))}</time>'
    except (ValueError, OverflowError):
        return safe


def filters(query, logins=False):
    keys = [key for key in FILTERS if not (logins and key == 'conversation_id')]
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
        for call in calls:
            if isinstance(call, dict):
                rows.append('<tr>' + ''.join('<td>' + html(call.get(k)) + '</td>' for k in (
                    'purpose', 'model', 'prompt_tokens', 'completion_tokens', 'total_tokens')) + '</tr>')
        if rows:
            result.extend(('<details><summary>模型调用明细</summary><div class="tablewrap"><table>',
                           '<thead><tr><th>用途</th><th>模型</th><th>输入 token</th><th>输出 token</th><th>总 token</th></tr></thead>',
                           '<tbody>', ''.join(rows), '</tbody></table></div></details>'))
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
    return (f'<section class="attempt"><h4>第 {number} 次请求 · {status}</h4><dl>{details}</dl>' +
            chart_info(attempt.get('chart')) + usage_info(attempt.get('usage')) + '</section>')


def message(role, record):
    speaker = '用户' if role == 'user' else '癸癸'
    if not isinstance(record, dict):
        return '<p class="sub">尚无已保存的' + speaker + '消息。</p>'
    detail = ('<details><summary>详细分析</summary><p>' + html(record['detail']) + '</p></details>'
              if record.get('detail') else '')
    return (f'<div class="message {role}"><div class="meta"><strong>{speaker}</strong>' +
            timestamp(record.get('at')) + '</div><p>' + html(record.get('content'), '') + '</p>' + detail + '</div>')


def turn_card(turn):
    account = html(turn.get('account'))
    heading = html(turn.get('conversation_title'), '未命名会话')
    conversation = turn.get('conversation_id')
    account_ref = {'account': turn['account']} if turn.get('account') else {}
    if conversation:
        heading = '<a href="' + link(TURNS, dict(account_ref, conversation_id=conversation)) + '">' + heading + '</a>'
    records = turn.get('attempts') or []
    attempts = ''.join(attempt_info(a, n) for n, a in enumerate(records, 1) if isinstance(a, dict))
    if not attempts:
        attempts = '<p class="sub">此轮没有请求记录，无法还原当时命盘、登录 IP、token 用量或响应耗时。</p>'
    return ('<article class="card"><h2>' + heading + '</h2><p class="meta"><span>账号 ' + account +
            '</span><span>会话 <code>' + html(conversation) + '</code></span></p>' +
            message('user', turn.get('user')) + message('assistant', turn.get('assistant')) + attempts + '</article>')


def page_shell(page, query, content, *, logins=False, browser_session=False):
    values = filters(query, logins)
    path = LOGINS if logins else TURNS
    title = '登录记录' if logins else '对话记录'
    nav = ''.join('<a href="' + link(href, filters(query, only_login)) + '"' +
                  (' aria-current="page"' if href == path else '') + '>' + label + '</a>'
                  for href, only_login, label in ((TURNS, False, '对话记录'), (LOGINS, True, '登录记录')))
    if browser_session:
        nav += (f'<form class="signout" method="post" action="{ADMIN}/logout">'
                '<button type="submit">退出登录</button></form>')
    labels = {'account': '账号', 'conversation_id': '会话 ID', 'from': '开始时间（含时区）',
              'to': '结束时间（含时区）', 'limit': '每页条数'}
    inputs = []
    for key in FILTERS:
        if logins and key == 'conversation_id':
            continue
        attrs = 'type="number" min="1"' if key == 'limit' else 'type="text"'
        if key in ('from', 'to'):
            attrs += ' placeholder="2026-01-01T00:00Z"'
        inputs.append(f'<label>{labels[key]}<input {attrs} name="{key}" value="{html(values.get(key), "")}"></label>')
    controls = []
    if query.get('cursor'):
        controls.append('<a href="' + link(path, values) + '">回到第一页</a>')
    if page.get('next_cursor') is not None:
        controls.append('<a rel="next" href="' + link(path, dict(values, cursor=page['next_cursor'])) + '">下一页</a>')
    json_path = ADMIN + ('/logins' if logins else '/turns')
    json_params = dict(values)
    cursor = query.get('cursor')
    if isinstance(cursor, (list, tuple)):
        cursor = cursor[0] if cursor else None
    if cursor:
        json_params['cursor'] = cursor
    json_link = '' if browser_session else f' <a href="{link(json_path, json_params)}">本页 JSON</a>'
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><title>{title} · 癸癸管理</title><style>{CSS}</style></head>'
            f'<body><main><header><h1>{title}</h1><nav aria-label="管理页面">{nav}</nav></header>'
            f'<form method="get" action="{path}">{"".join(inputs)}<button type="submit">查询</button>'
            f'<a href="{path}">清空筛选</a></form><p class="hint">时间以北京时间（UTC+08:00）显示。{json_link}</p>{content}'
            f'<nav class="links" aria-label="分页">{"".join(controls)}</nav></main></body></html>')


def render(page, query, *, browser_session=False):
    cards = ''.join(turn_card(row) for row in page['turns'])
    return page_shell(page, query, cards or '<p>没有符合条件的对话记录。</p>', browser_session=browser_session)


def render_logins(page, query, *, browser_session=False):
    rows = ''.join('<tr><td>' + html(row.get('account')) + '</td><td>' + timestamp(row.get('at')) +
                   '</td><td>' + html(row.get('ip')) + '</td></tr>' for row in page['logins'])
    table = ('<div class="tablewrap"><table><thead><tr><th>账号</th><th>登录时间</th><th>登录 IP</th></tr></thead>'
             '<tbody>' + rows + '</tbody></table></div>') if rows else '<p>没有符合条件的登录记录。</p>'
    return page_shell(page, query, table, logins=True, browser_session=browser_session)
