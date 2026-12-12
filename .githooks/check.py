"""Require a new dated entry in the root README for each individual commit."""
import re
import subprocess
import sys


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def log(rev):
    if not git('ls-tree', '--name-only', rev, '--', 'README.md'):
        return []
    text = git('show', rev + ':README.md')
    section = re.search(r'^## 更改日志\s*$(.*?)(?=^## |\Z)', text, re.M | re.S)
    if not section:
        return []
    return re.findall(r'^- \d{4}-\d{2}-\d{2} · [^\s\n].*$', section[1], re.M)


def check(before, after):
    old = log(before) if before else []
    new = log(after)
    if not new or new[0] in old or (old and new[-len(old):] != old):
        raise SystemExit(f'{after[:10]} 请在根 README.md 的「更改日志」顶部新增一条 “- YYYY-MM-DD · 改动和验证结果”，保留历史。')


def commits(base, head):
    if not head.strip('0'):
        return
    if not base.strip('0'):
        base = 'origin/main'
    for sha in git('rev-list', '--reverse', head, '^' + base).splitlines():
        parents = git('show', '-s', '--format=%P', sha).split()
        check(parents[0] if parents else None, sha)
        print('README OK', sha)


if __name__ == '__main__':
    if sys.argv[1] == 'staged':
        check('HEAD', git('write-tree'))
    elif sys.argv[1] == 'push':
        for line in sys.stdin:
            ref, head, target, base = line.split()
            if target.startswith('refs/heads/'):
                commits(base if target == 'refs/heads/main' else 'origin/main', head)
    else:
        commits(sys.argv[1], sys.argv[2])
