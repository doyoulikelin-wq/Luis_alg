"""Publish without rewriting history. The main branch requires the GitHub README check."""
import subprocess
import sys
import time


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def push(ref):
    subprocess.run(['git', 'push', 'origin', ref], check=True)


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
        print('正在等待 GitHub 检查每个提交的 README…', flush=True)
        for _ in range(60):
            status = subprocess.check_output([
                'gh', 'api', 'repos/{owner}/{repo}/commits/' + commit + '/check-runs',
                '--jq', '[.check_runs[] | select(.name=="README changelog" and .app.slug=="github-actions")][0].conclusion // ""'
            ], text=True).strip()
            if status == 'success':
                break
            if status:
                raise SystemExit(f'GitHub README 检查结果 {status}，main 尚未更新。')
            time.sleep(3)
        else:
            raise SystemExit('GitHub 检查仍未完成。请稍后重新运行 python3 .githooks/publish.py。')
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
