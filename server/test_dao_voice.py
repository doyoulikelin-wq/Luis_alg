"""Run without the ASR model, real audio, or a microphone."""
import io
import socketserver
import tempfile
import threading
import unittest
import wave
from email.message import Message
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dao_voice as voice
from storage import Fault


def recording(samples=8000, rate=16000, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setparams((channels, 2, rate, 0, 'NONE', 'NONE'))
        wav.writeframes(b'\x10\x00' * samples * channels)
    return buf.getvalue()


def handler(data, mime='audio/wav'):
    headers = Message()
    headers['Content-Type'] = mime
    headers['Content-Length'] = str(len(data))
    return SimpleNamespace(headers=headers, rfile=io.BytesIO(data))


class DaoVoiceTests(unittest.TestCase):
    def reject(self, req, status):
        with self.assertRaises(Fault) as raised:
            voice.transcribe(req)
        self.assertEqual(raised.exception.status, status)

    def test_transport_rejects_before_read(self):
        req = handler(b'')
        req.headers.replace_header('Content-Length', str(voice.MAX_UPLOAD + 1))
        req.rfile = None
        self.reject(req, 413)
        del req.headers['Content-Length']
        self.reject(req, 411)
        self.reject(handler(recording(), 'audio/webm'), 415)

    def test_wav_limits_and_corruption(self):
        data = recording()
        with patch.object(voice, '_request', return_value='测试') as send:
            oversized_fmt = data[:16] + len(data).to_bytes(4, 'little') + data[20:]
            for content in [data[:-1], data[8:], oversized_fmt, b'not a WAV', recording(7999),
                            recording(rate=44100), recording(channels=2)]:
                self.reject(handler(content), 422)
            self.reject(handler(recording(960001)), 413)
            send.assert_not_called()
            result = voice.transcribe(handler(recording(960000)))
            self.assertEqual(result['duration_ms'], 60000)

    def test_unix_worker_receives_just_pcm(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp, patch.object(voice, 'SOCKET', tmp+'/asr'):
            with socketserver.UnixStreamServer(voice.SOCKET, voice.VoiceHandler) as worker:
                worker.decode = Mock(return_value='  日坐比肩。 ')
                worker.timeout = 2
                thread = threading.Thread(target=worker.handle_request)
                thread.start()
                out = voice.transcribe(handler(recording()))
                thread.join(3)
                self.assertFalse(thread.is_alive())
                worker.decode.assert_called_once_with(b'\x10\x00' * 8000)
                self.assertEqual(out, {'duration_ms': 500, 'text': '日坐比肩。', 'engine': voice.ENGINE})

    def test_worker_errors_release_slot(self):
        with patch.object(voice, 'SLOTS', threading.BoundedSemaphore(1)):
            with patch.object(voice, '_request', side_effect=[TimeoutError(), '。', '八字']):
                with voice.SLOTS:
                    self.reject(handler(recording()), 429)
                self.reject(handler(recording()), 503)
                self.reject(handler(recording()), 422)
                self.assertEqual(voice.transcribe(handler(recording()))['text'], '八字')
