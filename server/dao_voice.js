// Record in memory and return an editable draft. There is no automatic send.
(() => {
  'use strict';
  if (typeof AudioWorkletProcessor !== 'undefined') {
    class DaoRecorder extends AudioWorkletProcessor {
      process(inputs) {
        const channel = inputs[0]?.[0];
        if (channel) this.port.postMessage(channel);
        return true;
      }
    }
    registerProcessor('dao-recorder', DaoRecorder);
    return;
  }

  const scriptURL = document.currentScript?.src || '/guiguillm/dao_voice.js';
  const Context = window.AudioContext || window.webkitAudioContext;
  const rate = 16000, limit = 60;

  function wav(recording) {
    const {samples, chunks, sampleRate} = recording;
    if (samples < sampleRate / 2) throw new Error('录音太短，请说完一句话再停止。');
    const pcm = new Float32Array(samples);
    let offset = 0;
    for (const block of chunks) { pcm.set(block, offset); offset += block.length; }
    const count = Math.min(limit * rate, Math.floor(samples * rate / sampleRate));
    const buffer = new ArrayBuffer(44 + count * 2);
    const view = new DataView(buffer);
    const put = (at, value) => view.setUint32(at, value, true);
    const word = (at, str) => { for (let i = 0; i < str.length; i++) view.setUint8(at + i, str.charCodeAt(i)); };
    word(0, 'RIFF'); put(4, buffer.byteLength - 8); word(8, 'WAVEfmt '); put(16, 16);
    view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    put(24, rate); put(28, rate * 2);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    word(36, 'data'); put(40, count * 2);
    // Average each target time interval, including fractional samples at 44.1 kHz.
    const scale = sampleRate / rate;
    for (let i = 0; i < count; i++) {
      const start = i * scale, end = Math.min(samples, (i + 1) * scale);
      let value = 0;
      for (let j = Math.floor(start); j < end; j++) {
        value += pcm[j] * (Math.min(end, j + 1) - Math.max(start, j));
      }
      view.setInt16(44 + 2 * i, Math.max(-32768, Math.min(32767, Math.round(value / scale * 32768))), true);
    }
    return buffer;
  }

  window.DaoVoice = function ({onState, onText, onError, onUnauthorized}) {
    let current = null;
    const supported = !!(window.isSecureContext && Context && navigator.mediaDevices?.getUserMedia);
    function setState(item, state, seconds = 0) {
      if (current !== item) return;
      item.state = state;
      onState(state, seconds);
    }
    function release(item) {
      clearInterval(item.tick);
      clearTimeout(item.timeout);
      if (item.processor?.port) item.processor.port.close();
      if (item.processor) item.processor.onaudioprocess = null;
      item.processor?.disconnect();
      item.source?.disconnect();
      item.stream?.getTracks().forEach(track => track.stop());
      if (item.context && item.context.state !== 'closed') item.context.close().catch(() => {});
      item.context = item.stream = item.source = item.processor = null;
    }
    function cancel() {
      const item = current;
      if (!item) return;
      current = null;
      release(item);
      item.upload?.abort();
      item.chunks.length = 0;
      onState('idle', 0);
    }
    function fail(item, message) {
      if (item !== current) return;
      cancel();
      onError(message);
    }
    function append(item, data) {
      if (item !== current || item.state !== 'recording') return;
      const remaining = limit * item.sampleRate - item.samples;
      const clip = data.subarray(0, remaining);
      item.chunks.push(clip);
      item.samples += clip.length;
      if (data.length >= remaining) stop();
    }
    async function start() {
      if (current) return;
      if (!supported) { onError('当前浏览器无法录音。请在系统浏览器用 HTTPS 打开，或使用键盘听写。'); return; }
      const item = current = {chunks: [], samples: 0};
      setState(item, 'requesting');
      item.timeout = setTimeout(() => fail(item, '麦克风启动超时，请检查浏览器授权后重试。'), 30000);
      try {
        // Safari needs the context and resume call during the user's tap.
        const context = item.context = new Context();
        const running = context.resume().catch(() => false);
        const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}, video: false});
        if (current !== item) { stream.getTracks().forEach(track => track.stop()); return; }
        item.stream = stream;
        item.sampleRate = context.sampleRate;
        stream.getAudioTracks()[0].onended = () => fail(item, '麦克风已断开，请重新录音。');
        if (await running === false) { fail(item, '音频未启动，请重新点击录音。'); return; }
        if (current !== item) return;
        item.source = context.createMediaStreamSource(stream);
        if (context.audioWorklet && window.AudioWorkletNode) {
          try {
            await context.audioWorklet.addModule(scriptURL);
            if (current !== item) return;
            const node = item.processor = new AudioWorkletNode(context, 'dao-recorder');
            node.port.onmessage = e => append(item, e.data);
            node.onprocessorerror = () => fail(item, '录音中断，请重新开始。');
          } catch {
            // Some older Safari/WebView versions expose audioWorklet but reject loading a module.
            if (current !== item) return;
          }
        }
        if (!item.processor) {
          item.processor = context.createScriptProcessor(2048, 1, 1);
          item.processor.onaudioprocess = e => append(item, e.inputBuffer.getChannelData(0).slice());
        }
        // Both processors emit silence. No microphone signal is played through the speakers.
        item.source.connect(item.processor);
        item.processor.connect(context.destination);
        clearTimeout(item.timeout);
        const since = performance.now();
        let previous = 0;
        item.tick = setInterval(() => {
          const seconds = Math.floor((performance.now() - since) / 1000);
          if (seconds >= limit) stop();
          else if (seconds > previous) { previous = seconds; setState(item, 'recording', seconds); }
        }, 200);
        setState(item, 'recording');
      } catch (error) {
        const message = {
          NotAllowedError: '麦克风权限未开启。请在浏览器的网站设置中允许使用麦克风。',
          NotFoundError: '没有找到麦克风，可改用键盘听写。',
          NotReadableError: '无法使用麦克风，请检查其他应用是否正占用它。'
        }[error.name];
        fail(item, message || '录音未能启动，请用系统浏览器重试或改用键盘听写。');
      }
    }
    async function stop() {
      const item = current;
      if (item?.state !== 'recording') return;
      setState(item, 'transcribing', Math.round(item.samples / item.sampleRate));
      release(item);
      let body;
      try { body = wav(item); } catch (e) { fail(item, e.message); return; }
      item.chunks.length = 0;
      item.upload = new AbortController();
      item.timeout = setTimeout(() => item.upload.abort(), 70000);
      let response, payload;
      try {
        response = await fetch('/guiguillm/api/dao/voice', {
          method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'audio/wav'},
          body, signal: item.upload.signal
        });
        payload = await response.json();
      } catch (e) {
        fail(item, e.name === 'AbortError' ? '转写超时，请分段录音。' : '语音转写连接中断，请重试。');
        return;
      }
      if (current !== item) return;
      if (!response.ok || !payload.text?.trim()) {
        fail(item, payload.error?.message || '没有听清，请再说一次。');
        if (response.status === 401) onUnauthorized?.();
        return;
      }
      cancel();
      onText(payload.text.trim());
    }
    function hidden() { if (document.hidden && current?.state !== 'transcribing') cancel(); }
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', cancel);
    function destroy() {
      cancel();
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', cancel);
    }
    return {start, stop, cancel, destroy, supported, get state() { return current?.state || 'idle'; }};
  };
})();
