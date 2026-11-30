/* Shared browser voice controller. Audio is captured only after an explicit Start action. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AskLitVoice = factory();
})(typeof window !== 'undefined' ? window : globalThis, function () {
  'use strict';
  const FILE = '[\\w.\\-]+\\.(?:pdf|docx?|txt|md|pptx|xlsx|csv|html?|odt)';
  const PAGE = '(?:\\s*,?\\s*(?:pages?|pp?\\.)\\s*\\d+(?:\\s*[-\\u2013]\\s*\\d+)?)?';
  const LEAD =
    '(?:(?:according to|based on|per|from|in|see|as (?:stated|described) in)\\s+(?:the\\s+)?(?:(?:document|file|source)\\s+)?)?';
  const NUM = '#?\\d+(?:\\s*(?:,|and|&|-)\\s*#?\\d+)*';
  const escapeRe = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  /* The answer without source mentions, for read-aloud only. Keep in sync with spoken_text() in speech.py. */
  function speakable(text, sources) {
    let out = String(text || '');
    const names = [
      ...new Set(
        (Array.isArray(sources) ? sources : [])
          .map(s => s && s.filename)
          .filter(Boolean)
          .map(String)
      ),
    ].sort((a, b) => b.length - a.length);
    for (const name of names)
      out = out.replace(new RegExp(LEAD + escapeRe(name) + PAGE + '\\s*,?', 'gi'), ' ');
    out = out
      .replace(new RegExp(LEAD + FILE + PAGE + '\\s*,?', 'gi'), ' ')
      .replace(/\((?:see\s+)?(?:sources?|pages?|pp?\.)[^)]*\)/gi, ' ')
      .replace(/\[\s*\d+(?:\s*[,;\u2013-]\s*\d+)*\s*\]/g, ' ')
      .replace(new RegExp(LEAD + '\\bsources?\\s*' + NUM + '\\s*,?', 'gi'), ' ')
      .replace(/\(\s*[,;]?\s*\)/g, ' ')
      .replace(/[ \t]+/g, ' ')
      .replace(/\s+([,.;:!?])/g, '$1')
      .replace(/[,;:]+\s*([.!?])/g, '$1');
    return out.trim();
  }
  /* Browsers expose no gender metadata, so a persona is matched by well-known voice names (best effort). */
  const FEMININE = /\b(samantha|karen|moira|tessa|victoria|susan|zira|jenny|aria|hazel|fiona|allison|ava|nicky|female|woman)\b/i;
  const MASCULINE = /\b(daniel|alex|fred|david|mark|guy|ryan|tom|oliver|aaron|arthur|rishi|male|man)\b/i;
  function pickVoice(voices, lang, persona) {
    const language = (lang || '').slice(0, 2).toLowerCase();
    const pool = voices.filter(
      (v) => v.lang === lang || v.lang?.slice(0, 2).toLowerCase() === language
    );
    const wanted = persona === 'feminine' ? FEMININE : persona === 'masculine' ? MASCULINE : null;
    const best = (list) => list.find((v) => v.localService) || list[0];
    if (wanted) {
      const match = pool.filter((v) => wanted.test(v.name) && !(persona === 'masculine' && FEMININE.test(v.name)));
      if (match.length) return best(match);
    }
    return (
      voices.find((v) => v.localService && v.lang === lang) ||
      voices.find((v) => v.lang === lang) ||
      null
    );
  }
  function wavHeader(frames, rate) {
    const buffer = new ArrayBuffer(44),
      view = new DataView(buffer);
    const write = (offset, text) =>
      [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
    write(0, 'RIFF');
    view.setUint32(4, 36 + frames * 2, true);
    write(8, 'WAVE');
    write(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, rate, true);
    view.setUint32(28, rate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    write(36, 'data');
    view.setUint32(40, frames * 2, true);
    return buffer;
  }

  async function readVoiceStream(response, play) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = '', size = 0;
    const chunks = [];
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) throw new Error('The voice response was interrupted.');
        pending += decoder.decode(value, { stream: true });
        let end;
        while ((end = pending.indexOf('\n')) !== -1) {
          const event = JSON.parse(pending.slice(0, end));
          pending = pending.slice(end + 1);
          if (event.detail) {
            throw Object.assign(new Error(event.detail), { status: event.status, code: event.code });
          }
          if (event.result) {
            if (size) {
              // Keep the complete WAV for the existing Read reply control.
              const wav = new Blob([wavHeader(size / 2, 24000), ...chunks], { type: 'audio/wav' });
              event.result.voice_audio = await new Promise((resolve, reject) => {
                const file = new FileReader();
                file.onload = () => resolve(file.result.split(',')[1]);
                file.onerror = () => reject(file.error);
                file.readAsDataURL(wav);
              });
            }
            return event.result;
          }
          const pcm = Uint8Array.from(atob(event.audio), c => c.charCodeAt(0));
          size += pcm.byteLength;
          if (pcm.byteLength % 2 || size > 24000 * 2 * 120) throw new Error('Invalid voice audio.');
          chunks.push(pcm);
          play(pcm);
        }
      }
    } finally {
      await reader.cancel();
      reader.releaseLock();
    }
  }

  // One socket per spoken turn. Buffer only the microphone frames captured
  // while the authenticated chat request and socket handshake are opening.
  function liveMicrophone(play) {
    let socket, ended = false, stopped = false;
    const pending = [];
    function send(frame) {
      if (stopped) return;
      if (socket?.readyState === WebSocket.OPEN) socket.send(frame);
      else pending.push(frame);
    }
    return {
      write: send,
      end() { if (!ended) { ended = true; send('end'); } },
      stop() {
        stopped = true;
        pending.length = 0;
        socket?.close();
      },
      async request(path, body, credentials) {
        if (stopped) throw new DOMException('Voice stopped.', 'AbortError');
        const url = new URL(path + '/live', window.location.href);
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
        socket = new WebSocket(url);
        const input = new ReadableStream({
          start(controller) {
            const encoder = new TextEncoder();
            socket.onopen = () => {
              if (stopped) return socket.close();
              socket.send(JSON.stringify({ body, ...credentials }));
              for (const frame of pending) socket.send(frame);
              pending.length = 0;
            };
            socket.onmessage = event => controller.enqueue(encoder.encode(event.data.trimEnd() + '\n'));
            socket.onclose = () => controller.close();
          },
          cancel() { socket.onmessage = socket.onclose = null; socket.close(); },
        });
        try {
          return await readVoiceStream(new Response(input), play);
        } catch (error) {
          if (stopped) throw new DOMException('Voice stopped.', 'AbortError');
          throw error;
        } finally {
          socket.close();
        }
      },
    };
  }

  function createVoiceController(options) {
    const env = options.env || window;
    let epoch = 0,
      active = false,
      stage = '',
      config = {},
      recognition = null;
    let stream = null,
      context = null,
      player = null,
      audioUrl = null;
    let listenTimer = null,
      playbackTimer = null,
      sessionTimer = null,
      turns = 0;
    let finishRecording = null, liveTurn = null;
    let playbackContext = null, scheduledUntil = 0, lastSource = null;
    function streamPlayback() {
      const version = epoch;
      if (!active || !playbackContext || config.mode !== 'voice-to-voice') return null;
      return bytes => {
        if (!active || epoch !== version || !playbackContext || !bytes.length) return;
        const ctx = playbackContext;
        const buffer = ctx.createBuffer(1, bytes.length / 2, 24000);
        const samples = buffer.getChannelData(0), view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
        for (let i = 0; i < samples.length; i++) samples[i] = view.getInt16(i * 2, true) / 32768;
        const source = ctx.createBufferSource();
        source.buffer = buffer;
        source.connect(ctx.destination);
        const start = Math.max(ctx.currentTime + (lastSource ? 0 : 0.08), scheduledUntil);
        source.start(start);
        scheduledUntil = start + buffer.duration;
        if (!lastSource) state('Speaking…');
        lastSource = source;
      };
    }
    function state(next) {
      stage = next;
      options.onState?.({ active, stage });
    }
    function releaseCapture() {
      clearTimeout(listenTimer);
      const old = recognition;
      recognition = null;
      if (old) {
        old.onend = old.onresult = old.onerror = old.onspeechend = null;
        try {
          old.abort();
        } catch {}
      }
      stream?.getTracks().forEach((track) => track.stop());
      stream = null;
      if (context) void context.close().catch(() => {});
      context = null;
      finishRecording = null;
    }
    function releasePlayback() {
      clearTimeout(playbackTimer);
      if (playbackContext) void playbackContext.close().catch(() => {});
      playbackContext = lastSource = null;
      scheduledUntil = 0;
      env.speechSynthesis?.cancel();
      if (player) {
        player.onended = player.onerror = null;
        player.pause();
        player.src = '';
        player = null;
      }
      if (audioUrl) env.URL.revokeObjectURL(audioUrl);
      audioUrl = null;
    }
    function stop() {
      liveTurn?.stop();
      liveTurn = null;
      ++epoch;
      active = false;
      clearTimeout(sessionTimer);
      releaseCapture();
      releasePlayback();
      state('');
    }
    function fail(message) {
      stop();
      options.onError?.(message instanceof Error ? message.message : message);
    }
    /* Transcription (listen) and read-aloud (speak) choose Browser or Service independently. */
    function modes(value) {
      const base = value.mode || 'browser';
      return { ...value, listenMode: value.listenMode || base, speakMode: value.speakMode || base };
    }
    async function check(version, direction) {
      if (config.mode === 'voice-to-voice') {
        const policy = await options.getPolicy();
        if (!policy.voice_model || policy.voice_unavailable || policy.enabled === false)
          throw new Error('Voice-to-voice is unavailable. You can type your question.');
        config.liveMicrophone = policy.voice_model === 'amazon-nova-2.5-sonic' && !!options.onLive;
        return version === epoch && active;
      }
      const service = (direction === 'speak' ? config.speakMode : config.listenMode) === 'service';
      const policy = service ? await options.getPolicy() : {};
      if (version !== epoch || !active) return false;
      const allowed = direction === 'speak' ? policy.paid_tts ?? policy.paid : policy.paid_stt ?? policy.paid;
      if (service && !allowed)
        throw new Error(
          'Paid voice is unavailable for this organization. Select Browser.'
        );
      return true;
    }
    async function received(text, version) {
      if (version !== epoch || !active) return;
      releaseCapture();
      text = text.trim();
      if (!text) return fail('No speech was detected. Try again.');
      if (text.length > 8000)
        return fail('That message is too long. Use a shorter recording.');
      if (config.loop && ++turns > 12)
        return fail('Start a new conversation to continue using voice.');
      state(config.loop ? 'Thinking…' : 'Review the text, then send.');
      try {
        await options.onTranscript(text, !!config.loop);
      } catch (e) {
        if (version === epoch) fail(e);
      }
    }
    function browserListen(version) {
      const Recognition = env.SpeechRecognition || env.webkitSpeechRecognition;
      if (!Recognition)
        throw new Error(
          'This browser does not support speech recognition. You can still type or read replies aloud.'
        );
      const rec = new Recognition();
      recognition = rec;
      rec.lang = config.lang || env.navigator.language || 'en-US';
      rec.continuous = false;
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      const results = new Map();
      let ended = false;
      rec.onresult = (event) => {
        if (version !== epoch || !active || ended) return;
        for (let i = event.resultIndex; i < event.results.length; i++)
          if (event.results[i].isFinal)
            results.set(i, event.results[i][0].transcript);
      };
      rec.onspeechend = () => {
        if (version === epoch)
          try {
            rec.stop();
          } catch {}
      };
      rec.onerror = (event) => {
        if (version !== epoch || !active || ended) return;
        const messages = {
          'not-allowed':
            'Microphone permission was denied. Enable it in your browser to use voice.',
          'audio-capture': 'No microphone is available.',
          network:
            'Browser speech recognition could not connect. Try again or type your message.',
          'no-speech': 'No speech was detected. Try again.',
        };
        fail(messages[event.error] || 'Speech recognition stopped. Try again.');
      };
      rec.onend = () => {
        if (version !== epoch || !active || ended) return;
        ended = true;
        recognition = null;
        void received([...results.values()].join(' '), version);
      };
      rec.start();
      state('Listening…');
      listenTimer = setTimeout(() => {
        if (version === epoch)
          fail('Listening timed out. Start voice again when you are ready.');
      }, 45000);
    }
    function wav(chunks, rate) {
      const length = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
      const samples = new Float32Array(length);
      let at = 0;
      for (const chunk of chunks) {
        samples.set(chunk, at);
        at += chunk.length;
      }
      const frames = Math.min(480000, Math.floor((length * 16000) / rate));
      const buffer = new ArrayBuffer(frames * 2), view = new DataView(buffer);
      for (let i = 0; i < frames; i++) {
        const sample = Math.max(
          -1,
          Math.min(1, samples[Math.floor((i * rate) / 16000)] || 0)
        );
        view.setInt16(i * 2, sample * (sample < 0 ? 32768 : 32767), true);
      }
      return new Blob([wavHeader(frames, 16000), buffer], { type: 'audio/wav' });
    }
    async function serviceListen(version) {
      const AudioContext = env.AudioContext || env.webkitAudioContext;
      if (
        !AudioContext ||
        !env.AudioWorkletNode ||
        !env.navigator.mediaDevices?.getUserMedia
      )
        throw new Error(
          'This browser cannot record service audio. Try Browser voice or type your message.'
        );
      const media = await env.navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      if (version !== epoch || !active) {
        media.getTracks().forEach((t) => t.stop());
        return;
      }
      stream = media;
      const ctx = new AudioContext();
      context = ctx;
      await ctx.audioWorklet.addModule(options.workletUrl);
      if (version !== epoch || !active) return;
      await ctx.resume();
      const source = ctx.createMediaStreamSource(media);
      const node = new env.AudioWorkletNode(ctx, 'asklit-recorder');
      let turn, resampleAt = 0;
      const preroll = [];
      function streamSamples(samples) {
        const step = ctx.sampleRate / 16000;
        const count = Math.ceil((samples.length - resampleAt) / step);
        const pcm = new DataView(new ArrayBuffer(count * 2));
        for (let i = 0; i < count; i++, resampleAt += step) {
          const value = Math.max(-1, Math.min(1, samples[Math.floor(resampleAt)]));
          pcm.setInt16(i * 2, value * (value < 0 ? 32768 : 32767), true);
        }
        resampleAt -= samples.length;
        if (pcm.byteLength < 256) return;
        if (turn) return turn.write(pcm.buffer);
        preroll.push(pcm.buffer);
        if (preroll.length > Math.ceil(0.45 * ctx.sampleRate / samples.length)) preroll.shift();
        if (!heard) return;
        if (++turns > 12) return fail('Start a new conversation to continue using voice.');
        turn = liveTurn = liveMicrophone(bytes => {
          if (version !== epoch || !active) return;
          if (!finishing) void finish();
          streamPlayback()?.(bytes);
        });
        for (const frame of preroll) turn.write(frame);
        preroll.length = 0;
        void Promise.resolve(options.onLive(turn)).catch(error => {
          if (version === epoch) fail(error);
        });
      }
      const chunks = [];
      let frames = 0,
        silent = 0,
        voiced = 0,
        heard = false,
        finishing = false;
      async function finish() {
        if (finishing || version !== epoch || !active) return;
        finishing = true;
        const audio = turn ? null : wav(chunks, ctx.sampleRate);
        if (heard && config.mode === 'voice-to-voice') {
          source.disconnect();
          node.disconnect();
          context = null;
          playbackContext = ctx;
        }
        releaseCapture();
        if (!heard) return fail('No speech was detected. Try again.');
        state(config.mode === 'voice-to-voice' ? 'Thinking…' : 'Transcribing…');
        if (turn) { turn.end(); return; }
        try {
          if (config.mode !== 'voice-to-voice' && !(await check(version, 'listen'))) return;
          if (config.mode === 'voice-to-voice') {
            if (++turns > 12) return fail('Start a new conversation to continue using voice.');
            const bytes = new Uint8Array(await audio.arrayBuffer());
            let binary = '';
            for (let pos = 0; pos < bytes.length; pos += 8192)
              binary += String.fromCharCode(...bytes.subarray(pos, pos + 8192));
            if (version === epoch && active) await options.onAudio(btoa(binary));
            return;
          }
          const text = await options.transcribe(audio);
          if (version === epoch) await received(text, version);
        } catch (e) {
          if (version === epoch) fail(e);
        }
      }
      finishRecording = finish;
      node.port.onmessage = (event) => {
        if (version !== epoch || !active || finishing) return;
        const samples = event.data;
        if (!config.liveMicrophone) chunks.push(samples);
        frames += samples.length;
        const loud =
          Math.sqrt(
            samples.reduce((sum, n) => sum + n * n, 0) / samples.length
          ) > 0.012;
        if (loud) {
          voiced += samples.length / ctx.sampleRate;
          heard = voiced >= (config.liveMicrophone ? 0.12 : 0.25);
          silent = 0;
        } else silent += samples.length / ctx.sampleRate;
        if (config.liveMicrophone) {
          const remaining = Math.round(30 * ctx.sampleRate) - (frames - samples.length);
          streamSamples(samples.subarray(0, Math.min(samples.length, remaining)));
        }
        if ((heard && silent > (config.mode === 'voice-to-voice' ? 0.95 : 1.4)) || frames / ctx.sampleRate >= 30)
          void finish();
        else if (!heard && frames / ctx.sampleRate > 10)
          fail('No speech was detected. Try again.');
      };
      source.connect(node);
      node.connect(ctx.destination); // The worklet outputs silence, never microphone feedback.
      state('Listening…');
      listenTimer = setTimeout(() => void finish(), 30000);
    }
    async function listen(version) {
      if (version !== epoch || !active) return;
      try {
        if (!(await check(version, 'listen'))) return;
        releasePlayback();
        if (config.mode === 'voice-to-voice' || config.listenMode === 'service') await serviceListen(version);
        else browserListen(version);
      } catch (e) {
        if (version === epoch) fail(e);
      }
    }
    async function start(value) {
      stop();
      config = modes({ mode: 'browser', loop: false, readReplies: true, ...value });
      active = true;
      turns = 0;
      const version = epoch;
      state('Starting…');
      sessionTimer = setTimeout(() => {
        if (active)
          fail('Voice paused after ten minutes. Start it again to continue.');
      }, 600000);
      await listen(version);
    }
    async function reply(rawText, sources, recordedAudio) {
      const text = speakable(rawText, sources);
      if (!active) return;
      const version = epoch;
      releaseCapture();
      function complete() {
        if (version !== epoch || !active) return;
        liveTurn = null;
        releasePlayback();
        if (config.loop) void listen(version);
        else stop();
      }
      if (lastSource && playbackContext) {
        if (playbackContext.currentTime >= scheduledUntil) complete();
        else lastSource.onended = complete;
        return;
      }
      if (config.mode === 'voice-to-voice' && !recordedAudio) return stop();
      if (!config.readReplies) return complete();
      if (!text || text.length > 8000)
        return fail(
          'This reply is too long to read aloud. Read it in the conversation.'
        );
      state('Speaking…');
      try {
        if (!recordedAudio && !(await check(version, 'speak'))) return;
        playbackTimer = setTimeout(
          () => {
            if (version === epoch) fail('Speech playback timed out.');
          },
          Math.max(120000, text.length * 100)
        );
        if (recordedAudio || config.speakMode === 'service') {
          const blob = recordedAudio
            ? new Blob([Uint8Array.from(atob(recordedAudio), c => c.charCodeAt(0))], { type: 'audio/wav' })
            : await options.synthesize(text);
          if (version !== epoch || !active) return;
          audioUrl = env.URL.createObjectURL(blob);
          const audio = new env.Audio(audioUrl);
          player = audio;
          audio.onended = complete;
          audio.onerror = () => {
            if (version === epoch)
              fail(
                'Audio could not play. Use Browser voice or read the reply.'
              );
          };
          await audio.play();
        } else {
          if (!env.speechSynthesis || !env.SpeechSynthesisUtterance)
            throw new Error('Read-aloud is not supported in this browser.');
          const chunks = text.match(/.{1,220}(?:\s|$)|.{1,220}/gs) || [text];
          let index = 0;
          const next = () => {
            if (version !== epoch || !active) return;
            if (index >= chunks.length) return complete();
            const utterance = new env.SpeechSynthesisUtterance(chunks[index++]);
            utterance.lang = config.lang || env.navigator.language || 'en-US';
            utterance.voice = pickVoice(
              env.speechSynthesis.getVoices(),
              utterance.lang,
              config.persona
            );
            utterance.onend = next;
            utterance.onerror = () => {
              if (version === epoch) fail('Read-aloud stopped. Try again.');
            };
            env.speechSynthesis.speak(utterance);
          };
          next();
        }
      } catch (e) {
        if (version === epoch) fail(e);
      }
    }
    async function read(text, value, sources, recordedAudio) {
      stop();
      config = modes({ mode: 'browser', ...value, readReplies: true, loop: false });
      active = true;
      await reply(text, sources, recordedAudio);
    }
    const hidden = () => {
      if (env.document?.hidden) stop();
    };
    env.document?.addEventListener('visibilitychange', hidden);
    return {
      start,
      streamPlayback,
      stop,
      reply,
      read,
      wait() {
        if (active) {
          ++epoch;
          releaseCapture();
          state('Thinking…');
        }
      },
      finish: () => finishRecording?.(),
      isActive: () => active,
      destroy() {
        stop();
        env.document?.removeEventListener('visibilitychange', hidden);
      },
    };
  }
  return { createVoiceController, speakable, pickVoice, readVoiceStream };
});
