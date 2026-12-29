"""从 server 单向生成离线模块。默认只检查，--write 才写入。"""
import argparse
import ast
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'server'

# 明列文件，删除副本或源文件时仍会检查。离线专用的适配器和测试单独维护。
SHARED = {
    'materials': (
        'classics_search.py', 'material_excerpt_index.json', 'material_excerpts.py',
        'material_preview.py', 'material_works.json', 'material_works.py', 'materials.py',
        'prepare_material_corpus.py', 'test_material_excerpts.py', 'test_materials.py',
    ),
    'llm': (
        'advisory.py', 'advisory_prompts.py', 'advisory_profile.py', 'advisory_citations.py',
        'advisory_context.py', 'advisory_routing.py', 'reading_tools.py', 'advisory_response.py', 'light_dialogue.py',
        'classics.json', 'feng_shui.py', 'luck_periods.py', 'lunar_months.json',
        'reading_context.py', 'reading_notes.py', 'solar_terms.json', 'streaming.py', 'usage_meter.py',
    ),
    'shape': ('ripple_score.py', 'shape_context.py', 'shape_knowledge.json', 'shape_knowledge.py'),
}

OFFLINE_KEY = """def private_file(env):
    name = os.environ.get(env)
    if not name:
        return ''
    try: return Path(name).read_text().strip()
    except (OSError, UnicodeError):return ''


"""

OFFLINE_GATEWAY = """    # The operator supplies the GX gateway. Chart requests cannot choose their own upstream.
    url = os.environ.get('GUIGUI_BLESSED_URL', '')
    endpoint = urlsplit(url)
    loopback_http = endpoint.scheme == 'http' and endpoint.hostname in ('127.0.0.1', 'localhost', '::1')
    if (not endpoint.hostname or endpoint.username or endpoint.password or endpoint.fragment
            or endpoint.query or not (endpoint.scheme == 'https' or loopback_http)):
        raise Fault(503, 'analysis_unconfigured', '算核连接配置有误。')
    token = private_file('GUIGUI_BLESSED_TOKEN')
"""

STORAGE_HEADER = '''"""Read-only pieces of the conversation memory algorithm. The caller owns the SQLite connection."""
import heapq
import math
import re
import time
from datetime import datetime, timezone


'''

LAB_HEADER = '''"""Assemble the model input and earlier turns for an isolated lab session."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import luck_periods
import reading_context
import storage as db
from storage import Fault

'''


def extract(source, header, names):
    """只取指定的顶层定义，保留注释与装饰器，不带入数据库初始化和账号操作。"""
    lines = source.splitlines()
    blocks = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            start = node.decorator_list[0] if node.decorator_list else node
            blocks[node.name] = '\n'.join(lines[start.lineno - 1:node.end_lineno])
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            blocks[node.targets[0].id] = '\n'.join(lines[node.lineno - 1:node.end_lineno])
    return (header + '\n\n\n'.join(blocks[name] for name in names) + '\n').encode()


def dialogue(name, text):
    # 离线调用只能通过环境变量提供凭据文件和网关地址。
    text, count = re.subn(r"private_file\('(GUIGUI_(?:OPENAI|MODEL)_KEY)', '[^']+'\)",
                          r"private_file('\1')", text)
    if count != (2 if name == 'streaming.py' else 0):
        raise SystemExit(f'{name} 的模型凭据读取方式有变，请核对离线适配器。')
    if name == 'streaming.py':
        text = text.replace('\nimport model_pool\n', '\nmodel_pool = None\n')
    if name == 'advisory.py':
        text = text.replace('import urllib.request\n', 'import urllib.request\nfrom urllib.parse import urlsplit\n')
        text = text[:text.index('def private_file(')] + OFFLINE_KEY + text[text.index('class NoRedirect('):]
        text = text[:text.index('    url', text.index('def analyze('))] + OFFLINE_GATEWAY + text[text.index('    raw=remote(url,token,upstream_input'):]
    return text.encode()


def replicas():
    for folder, names in SHARED.items():
        for name in names:
            if not (SERVER / name).is_file():
                raise SystemExit(f'缺少源文件 server/{name}')
            data = (SERVER / name).read_bytes()
            if folder == 'materials':
                data = data.replace(b'import storage as db', b'import material_storage as db')
                data = data.replace(b'from storage import Fault', b'from material_storage import Fault')
                if name == 'test_materials.py':
                    # 离线目录的账号表只有 id 和 username。
                    data = data.replace(b'import storage\n', b'import material_storage as storage\n')
                    data = data.replace(b'id,username,password_digest) VALUES(?,?,?)', b'id,username) VALUES(?,?)')
                    data = data.replace("[('a','甲','test'),('b','乙','test')]".encode(),
                                        "[('a','甲'),('b','乙')]".encode())
            elif name in ('advisory.py', 'streaming.py'):
                data = dialogue(name, data.decode())
            yield ROOT / folder / name, data

    yield ROOT / 'llm/storage.py', extract(
        (SERVER / 'storage.py').read_text(), STORAGE_HEADER, ('Fault', 'stamp', 'grams', 'memory'))
    yield ROOT / 'llm/lab_context.py', extract(
        (SERVER / 'lab_store.py').read_text(), LAB_HEADER,
        ('POSITIONS', 'normalize_pillars', 'civil_pillars', 'birth_pillars', 'saved_pillars', 'chart_input', 'test_memory'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='用服务端源码更新清单内的离线副本')
    args = parser.parse_args()
    files = dict(replicas())
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        print('更新' if args.write else '缺失或不一致', path.relative_to(ROOT))
        if args.write:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        changed += 1
    if changed and not args.write:
        raise SystemExit('请核对本地改动，再运行 python3 -B tools/check_modules.py --write')
    print(f'离线模块已核对 {len(files)} 份，更新 {changed} 份。')


if __name__ == '__main__':
    main()
