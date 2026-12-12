"""Check the standalone examples against the server implementation."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'server'


def same(label, left, right):
    if left != right:
        raise SystemExit(f'服务与离线实现不一致，请同步 {label}')


def functions(path):
    tree = ast.parse(path.read_bytes())
    return {n.name: ast.dump(n) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


for folder in ('materials', 'llm', 'shape'):
    for path in (ROOT / folder).iterdir():
        live = SERVER / path.name
        if not live.is_file() or path.suffix not in ('.json', '.py') or path.name.startswith('test_'):
            continue
        if path.name in ('storage.py', 'advisory.py', 'streaming.py'):
            continue
        data = path.read_bytes().replace(b'import material_storage as db', b'import storage as db')
        data = data.replace(b'from material_storage import Fault', b'from storage import Fault')
        same(path.relative_to(ROOT), data, live.read_bytes())

for offline, production in [('lab_context.py', 'lab_store.py'), ('storage.py', 'storage.py')]:
    source = functions(SERVER / production)
    for name, code in functions(ROOT / 'llm' / offline).items():
        same(f'{offline} / {name}', code, source.get(name))

# Only the credential lookup and upstream connection settings differ in the offline example.
def normalized(path):
    text = path.read_text().replace("private_file('GUIGUI_MODEL_KEY', '/etc/guigui/deepseek.key')",
                                    "private_file('GUIGUI_MODEL_KEY')")
    if path.name == 'advisory.py':
        text = text.replace('from urllib.parse import urlsplit\n', '')
        text = text[:text.index('def private_file(')] + text[text.index('class NoRedirect('):]
        text = text[:text.index('    url', text.index('def analyze('))] + text[text.index('    raw=remote(url,token,upstream_input'):]
    return ast.dump(ast.parse(text))


for name in ('advisory.py', 'streaming.py'):
    same(name, normalized(ROOT / 'llm' / name), normalized(SERVER / name))

print('测试台命盘、记忆、对话、形状与资料目录已核对。')
