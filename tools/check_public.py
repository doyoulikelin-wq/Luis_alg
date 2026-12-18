"""Keep deployment literals out of the public tree. Print filenames only."""
import re
import subprocess

# Loopback endpoints and example templates are usable in offline tests.
PRIVATE = re.compile(
    rb'https?://(?!127\.)(?:\d{1,3}\.){3}\d{1,3}\b'
    rb'|https?://[^/\s]+/[^\s)]*\badmin/chat\b'
    rb'|/(?:www/server|Users|home|root)/'
    rb'|/(?:opt|var/lib|run|etc)/(?!example-|homebrew\b|fonts\b|systemd/|nginx/)[\w.-]+'
)


def check():
    # Use the same index locally and in the CI checkout, even for partially staged changes.
    result = subprocess.run(['git', 'grep', '--cached', '-IlzE',
                             r'https?://|/(www|Users|home|root|opt|var/lib|run|etc)/'],
                            stdout=subprocess.PIPE)
    if result.returncode == 1:
        return
    result.check_returncode()
    failed = []
    for name in result.stdout.decode().split('\0'):
        if name and PRIVATE.search(subprocess.check_output(['git', 'show', ':' + name])):
            failed.append(name)
    if failed:
        raise SystemExit('请移除生产地址和私有目录，检查 ' + '、'.join(failed))


if __name__ == '__main__':
    check()
