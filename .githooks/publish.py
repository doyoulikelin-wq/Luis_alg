"""Fast-forward main only after both GitHub Actions checks pass on this commit."""
import json
import subprocess
import sys
import time


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def push(ref):
    subprocess.run(['git', 'push', 'origin', ref], check=True)


REQUIRED = ('README changelog', 'verify')


def wait_for_checks(commit):
    print('等待 GitHub 日志检查与完整测试通过…', flush=True)
    for _ in range(120):
        response = subprocess.check_output([
            'gh', 'api', f'repos/{{owner}}/{{repo}}/commits/{commit}/check-runs'
        ], text=True)
        checks = {run['name']: run['conclusion'] for run in json.loads(response)['check_runs']
                  if run['app']['slug'] == 'github-actions' and run['head_sha'] == commit}
        for name in REQUIRED:
            if checks.get(name) not in (None, 'success'):
                raise SystemExit(f'GitHub {name} 结果 {checks[name]}，main 尚未更新。')
        if all(checks.get(name) == 'success' for name in REQUIRED):
            return
        time.sleep(5)
    raise SystemExit('GitHub 检查尚未通过。请检查 Actions 后重新运行 python3 .githooks/publish.py。')


def publish():
    branch = git('symbolic-ref', '--short', 'HEAD')
    commit = git('rev-parse', 'HEAD')
    target = 'refs/heads/' + branch
    if git('ls-remote', 'origin', target).split()[:1] == [commit]:
        print('已同步', branch, commit)
        return
    if branch == 'main':
        staging = 'refs/heads/readme-check/' + commit
        push(commit + ':' + staging)
        wait_for_checks(commit)
    push(commit + ':' + target)
    if git('ls-remote', 'origin', target).split()[:1] != [commit]:
        raise SystemExit('请核对 GitHub 分支，远端提交与本地提交不一致。')
    print('已同步', branch, commit, flush=True)
    if branch == 'main':
        push(':' + staging)


if __name__ == '__main__':
    try:
        publish()
    except subprocess.CalledProcessError as error:
        sys.exit(f'同步中断（{error.returncode}）。请核对远端，解决后运行 python3 .githooks/publish.py。')
