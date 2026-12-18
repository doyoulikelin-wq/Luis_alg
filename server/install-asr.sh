#!/usr/bin/env bash
# Run as root in private staging folder containing voice-deps.tar, dao_voice.py, guigui-asr.service.
set -eu
umask 022
cd "$(dirname "$0")"
test "$(id -u)" = 0
getent group guigui >/dev/null
/usr/bin/python3 -I -B -c 'import platform,sys;assert platform.machine()=="x86_64" and sys.version_info[:2]==(3,11)'
echo "df3ce53a94bc042abb8f7d31316ca20b12fc569e0a29455225394e9d2580ffc6  voice-deps.tar" | sha256sum -c -
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
tar -xf voice-deps.tar -C "$stage"
(cd "$stage"; sha256sum -c SHA256SUMS)
base=/opt/example-app-asr
install -d -o root -g root -m 0755 "$base" "$base/model" "$base/lib"
install -o root -g root -m 0644 "$stage"/{LICENSE-X-ASR,LICENSE-sherpa-onnx,SOURCES.txt,SHA256SUMS} dao_voice.py "$base/"
/usr/bin/python3 -I -B - "$stage" "$base" <<'PY'
import sys,tarfile,zipfile,re
from pathlib import Path
stage,base = map(Path, sys.argv[1:])
for wheel in (stage/'wheels').glob('*.whl'):
    with zipfile.ZipFile(wheel) as z:
        z.extractall(base/'lib')
model=base/'model'
folder='sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05/'
with tarfile.open(stage/'xasr.tar.bz2','r:bz2') as tar:
    for name in ('decoder.onnx','encoder.int8.onnx','joiner.int8.onnx','tokens.txt'):
        (model/name).write_bytes(tar.extractfile(folder+name).read())
# Map Chinese tokens into the CJK hotword decoder without changing any vocabulary IDs.
tokens=(model/'tokens.txt').read_text()
zh=re.sub(r'^▁([一-龥]) ',r'\1 ',tokens,flags=re.M)
assert len(set(x.split()[0] for x in zh.splitlines()))==len(tokens.splitlines())
(model/'tokens.zh').write_text(zh)
(model/'NOTICE').write_text('tokens.zh is derived from X-ASR tokens.txt for Chinese dictation. A leading SentencePiece word separator was removed for individual Chinese characters. No ONNX weights were modified.\n')
sys.path.insert(0,str(base/'lib'))
import numpy, sherpa_onnx
print('CPU dependencies loaded:',numpy.__version__,sherpa_onnx.__version__)
PY
install -o root -g root -m 0644 guigui-asr.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable guigui-asr
systemctl restart guigui-asr
for n in {1..90}; do
    if test -S /run/example-app-asr/voice.sock && runuser -u guigui -- test -w /run/example-app-asr/voice.sock; then
        systemctl is-active guigui-asr
        exit 0
    fi
    sleep 0.5
done
echo "Voice worker not ready; see journalctl -u guigui-asr" >&2
exit 1
