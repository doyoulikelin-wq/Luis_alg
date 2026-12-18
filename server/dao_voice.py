"""Authenticated dictation adapter and isolated, local-only X-ASR worker."""
import io
import os
import re
import socket
import socketserver
import sys
import threading
import wave
from pathlib import Path

SOCKET = '/run/example-app-asr/voice.sock'
ENGINE = 'x-asr-480ms-zh-en-int8-20260605'
RATE = 16000
MAX_SAMPLES = RATE * 60
MAX_UPLOAD = 2 * MAX_SAMPLES + 4096
# A single CPU worker decodes one phrase at a time. Allow one waiting request.
SLOTS = threading.BoundedSemaphore(2)


def _pcm(handler):
    from storage import Fault

    headers = handler.headers
    if headers.get_content_type() != 'audio/wav':
        raise Fault(415, 'voice_format', '请使用论道的语音输入。')
    raw = headers.get('Content-Length', '')
    if not re.fullmatch(r'[0-9]{1,12}', raw) or headers.get('Transfer-Encoding'):
        raise Fault(411, 'voice_length', '录音长度缺失，请重新录音。')
    length = int(raw)
    if length > MAX_UPLOAD:
        raise Fault(413, 'voice_too_long', '每次最多录音 60 秒。')
    data = handler.rfile.read(length)
    try:
        if len(data) != length or int.from_bytes(data[4:8], 'little') + 8 != length:
            raise ValueError
        with wave.open(io.BytesIO(data)) as audio:
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (RATE, 1, 2):
                raise ValueError
            frames = audio.getnframes()
            if frames > MAX_SAMPLES:
                raise Fault(413, 'voice_too_long', '每次最多录音 60 秒。')
            pcm = audio.readframes(frames)
            if len(pcm) != 2 * frames:
                raise ValueError
    # wave raises RuntimeError when a sub-chunk extends past the RIFF boundary.
    except (ValueError, EOFError, RuntimeError, wave.Error):
        raise Fault(422, 'invalid_voice', '录音不完整或格式有误，请重新录音。') from None
    if frames < RATE // 2:
        raise Fault(422, 'voice_too_short', '录音太短，请说完一句话再停止。')
    return pcm


def _request(pcm):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(60)
        sock.connect(SOCKET)
        sock.sendall(pcm)
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile('rb') as f:
            response = f.read(16385)
    if not response.startswith(b'OK\n') or len(response) > 16384:
        raise OSError('asr_unavailable')
    return response[3:].decode().strip()


def transcribe(handler):
    """Use after lab authentication, origin check and per-account rate limiting."""
    from storage import Fault

    pcm = _pcm(handler)
    if not SLOTS.acquire(blocking=False):
        raise Fault(429, 'voice_busy', '语音转写繁忙，请稍后再试。')
    try:
        text = _request(pcm)
    except (OSError, UnicodeError):
        raise Fault(503, 'voice_unavailable', '语音转写暂时不可用，可用键盘听写或文字输入。') from None
    finally:
        SLOTS.release()
    if not any(ch.isalnum() for ch in text):
        raise Fault(422, 'voice_empty', '没有听清，请靠近麦克风再说一次。')
    return {'text': text, 'duration_ms': len(pcm) * 500 // RATE, 'engine': ENGINE}


# Only the standalone service imports native dependencies. Neither process writes audio to disk.
def recognizer(model):
    import numpy as np
    import sherpa_onnx

    engine = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(model / 'tokens.zh'), encoder=str(model / 'encoder.int8.onnx'),
        decoder=str(model / 'decoder.onnx'), joiner=str(model / 'joiner.int8.onnx'),
        num_threads=2, decoding_method='modified_beam_search', hotwords_score=3.0,
    )
    # Bias the decoder, never rewrite the user's words or commit a transcript to a turn.
    terms = ('日坐比肩 日坐正官 日坐正财 日坐伤官 日支藏干 年支 时支 月支 比肩 日坐 日柱 月柱 年柱 时柱 '
             '合盘 正官 伤官 劫财 日支 流年 流月 天干 地支 喜用神 喜用 藏干 命盘 命理 食神 七杀 '
             '正财 偏财 正印 偏印 本气 用神 忌神 婚姻 配偶 八字')
    hotwords = '/'.join(' '.join(word) for word in terms.split())

    def decode(pcm):
        signal = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
        if not signal.any():
            return ''
        stream = engine.create_stream(hotwords)
        stream.accept_waveform(RATE, signal)
        stream.accept_waveform(RATE, np.zeros(RATE, dtype=np.float32))
        stream.input_finished()
        while engine.is_ready(stream):
            engine.decode_stream(stream)
        return engine.get_result(stream).strip()

    return decode


class VoiceHandler(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        try:
            pcm = self.rfile.read(2 * MAX_SAMPLES + 1)
            if RATE <= len(pcm) <= 2 * MAX_SAMPLES and not len(pcm) % 2:
                text = self.server.decode(pcm)
                self.wfile.write(b'OK\n' + text.encode())
        except (TimeoutError, ConnectionError):
            return  # The client cancelled dictation.


def serve():
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / 'lib'))
    decode = recognizer(root / 'model')
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, VoiceHandler) as worker:
        worker.decode = decode
        os.chmod(SOCKET, 0o660)
        worker.serve_forever()


if __name__ == '__main__':
    serve()
