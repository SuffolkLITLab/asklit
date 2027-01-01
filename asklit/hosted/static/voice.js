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

  async function readVoiceStream(response, play, onAudioEnd) {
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
            throw Object.assign(new Error(event.detail + (/^[a-f0-9]{32}$/.test(event.diagnostic_id || '') ? ` Reference: ${event.diagnostic_id}` : '')), { status: event.status, code: event.code });
          }
          if (event.audio_end) {
            onAudioEnd?.();
            continue;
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

  async function fetchVoiceOpening(path, init, signal) {
    while (!signal.aborted) {
      const response = await fetch(path, { ...init, method: 'POST', signal, cache: 'no-store' });
      if (response.status === 202) {
        // Another listener is generating the same opening.
        await new Promise(resolve => setTimeout(resolve, 1000));
        continue;
      }
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw Object.assign(new Error(detail.detail || 'The opening could not be loaded.'), { code: detail.code });
      }
      return response.blob();
    }
    throw new DOMException('Voice stopped.', 'AbortError');
  }

  // One socket per spoken turn. Buffer only the microphone frames captured
  // while the authenticated chat request and socket handshake are opening.
  function liveMicrophone(model, play, onAudioEnd) {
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
              socket.send(JSON.stringify({ body, ...credentials, voice_model: model, audio_end_events: true }));
              for (const frame of pending) socket.send(frame);
              pending.length = 0;
            };
            socket.onmessage = event => controller.enqueue(encoder.encode(event.data.trimEnd() + '\n'));
            socket.onclose = () => controller.close();
          },
          cancel() { socket.onmessage = socket.onclose = null; socket.close(); },
        });
        try {
          return await readVoiceStream(new Response(input), play, onAudioEnd);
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
    let diagnosticStage = "other", stopReason = "";
    function diagnostic(error) {
      options.onDiagnostic?.(diagnosticStage, error);
    }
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
    let recorder = null, handoff = null, openingRequest = null;
    let playbackContext = null, scheduledUntil = 0, lastSource = null;
    function streamPlayback() {
      const version = epoch;
      if (!active || !playbackContext || config.mode !== 'voice-to-voice') return null;
      return bytes => {
        if (!active || epoch !== version || !playbackContext || !bytes.length) return;
        const ctx = playbackContext;
        const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
        let offset = 0;
        if (!lastSource) {
          // Skip digital silence at the head of a reply. Keep a short lead-in
          // for the onset of the first word, including quiet consonants.
          while (offset < bytes.length && Math.abs(view.getInt16(offset, true)) < 16) offset += 2;
          if (offset === bytes.length) return;
          offset = Math.max(0, offset - 480);
        }
        const buffer = ctx.createBuffer(1, (bytes.length - offset) / 2, 24000);
        const samples = buffer.getChannelData(0);
        for (let i = 0; i < samples.length; i++) samples[i] = view.getInt16(offset + i * 2, true) / 32768;
        const source = ctx.createBufferSource();
        source.buffer = buffer;
        source.connect(ctx.destination);
        const start = Math.max(ctx.currentTime + (lastSource ? 0 : 0.08), scheduledUntil);
        if (handoff) {
          // A chunk may arrive after a gap. Only retain input after the last
          // audible output sample, even if the transcript arrives much later.
          let i = samples.length - 1;
          while (i >= 0 && Math.abs(samples[i]) < 0.003) i--;
          if (i >= 0) {
            handoff.ended = false;
            handoff.after = start + (i + 1) / buffer.sampleRate;
            handoff.frames.length = 0;
            handoff.lead.length = 0;
          }
        }
        source.start(start);
        scheduledUntil = start + buffer.duration;
        if (!lastSource) state('Responding…');
        lastSource = source;
      };
    }
    function state(next) {
      stage = next;
      options.onState?.({ active, stage, stopReason, browserFallback: active && !!config.browserFallback, canFinish: stage === 'Listening…' && !!finishRecording });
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
      if (recorder) {
        recorder.node.port.onmessage = null;
        recorder.source.disconnect();
        recorder.node.disconnect();
        recorder = null;
      }
      handoff = null;
      stream?.getTracks().forEach((track) => track.stop());
      stream = null;
      if (context && playbackContext !== context) void context.close().catch(() => {});
      context = null;
      finishRecording = null;
    }
    function releasePlayback() {
      clearTimeout(playbackTimer);
      if (playbackContext && playbackContext !== context) void playbackContext.close().catch(() => {});
      playbackContext = lastSource = null;
      scheduledUntil = 0;
      env.speechSynthesis?.cancel();
      if (player) {
        player.onplaying = player.onended = player.onerror = null;
        player.pause();
        player.src = '';
        player = null;
      }
      if (audioUrl) env.URL.revokeObjectURL(audioUrl);
      audioUrl = null;
    }
    function stop(reason = "") {
      stopReason = typeof reason === "string" ? reason : "";
      openingRequest?.abort();
      openingRequest = null;
      liveTurn?.stop();
      liveTurn = null;
      ++epoch;
      active = false;
      clearTimeout(sessionTimer);
      releaseCapture();
      releasePlayback();
      state(stopReason ? 'Paused' : '');
    }
    function fail(message) {
      diagnostic(message);
      const text = message instanceof Error ? message.message : message;
      stop(text);
      // A quiet timeout is represented next to the microphone, not as a chat error.
      if (!/^No speech|^Listening timed out|^Voice paused/.test(text)) options.onError?.(text);
    }
    function fallback(error, text = '', opening = false) {
      if (!active || config.browserFallback || error?.code !== 'speech_allowance_reached') return false;
      const needsMic = !text || opening || config.loop;
      if (needsMic && !env.SpeechRecognition && !env.webkitSpeechRecognition) {
        fail(error.message + ' Browser speech recognition is unavailable here. You can type your message.');
        return true;
      }
      ++epoch;
      liveTurn?.stop();
      liveTurn = null;
      releaseCapture();
      releasePlayback();
      config = { ...config, mode: 'browser', listenMode: 'browser', speakMode: 'browser',
        liveMicrophone: false, browserFallback: true };
      const canSpeak = !!(env.speechSynthesis && env.SpeechSynthesisUtterance);
      config.readReplies &&= canSpeak;
      const hint = !text ? ' Browser voice is listening. Please repeat your message.' : ' Switched to browser voice.';
      options.onError?.(error.message + hint);
      if (text && config.readReplies) void reply(text, [], null, opening);
      else if (needsMic) void listen(epoch);
      else stop();
      return true;
    }
    /* Transcription (listen) and read-aloud (speak) choose Browser or Service independently. */
    function modes(value) {
      const base = value.mode || 'browser';
      return { ...value, listenMode: value.listenMode || base, speakMode: value.speakMode || base };
    }
    async function check(version, direction, freshPolicy) {
      if (config.mode === 'voice-to-voice') {
        const policy = freshPolicy || await options.getPolicy();
        if (version !== epoch || !active) return false;
        if (!policy.voice_model || policy.voice_unavailable || policy.enabled === false)
          throw new Error('Voice-to-voice is unavailable. You can type your question.');
        config.voiceModel = policy.voice_model;
        config.liveInputRate = policy.live_input_rate || (policy.voice_model === 'amazon-nova-2.5-sonic' ? 16000 : 0);
        config.liveMicrophone = !!config.liveInputRate && !!options.onLive;
        config.providerTurnDetection = config.liveMicrophone && ["gemini-3.8-live", "gpt-realtime-2.1"].includes(policy.voice_model) && policy.turn_detection === "provider";
        return true;
      }
      const service = (direction === 'speak' ? config.speakMode : config.listenMode) === 'service';
      const policy = service ? freshPolicy || await options.getPolicy() : {};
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
        return fail('After 12 voice questions, your latest question wasn’t sent. Select Resume voice and repeat it, or type it here.');
      state('Thinking…');
      try {
        await options.onTranscript(text, true);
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
    async function openRecorder(version) {
      diagnosticStage = "microphone";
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
      diagnosticStage = "worklet";
      await ctx.audioWorklet.addModule(options.workletUrl);
      if (version !== epoch || !active) return;
      await ctx.resume();
      if (version !== epoch || !active) return;
      const source = ctx.createMediaStreamSource(media);
      const node = new env.AudioWorkletNode(ctx, 'asklit-recorder', {
        processorOptions: { timestamps: true },
      });
      source.connect(node);
      node.connect(ctx.destination); // The worklet outputs silence.
      recorder = { ctx, node, source };
      diagnosticStage = "turn";
      return recorder;
    }
    function samplesAfter(event, ctx, after) {
      const samples = event.data.samples || event.data;
      const end = event.data.endTime ?? ctx.currentTime;
      if (end <= after) return samples.subarray(0, 0);
      const keep = Math.floor((end - after) * ctx.sampleRate);
      return keep >= samples.length ? samples : samples.subarray(samples.length - keep);
    }
    function bufferFollowUp(event) {
      if (!handoff || !recorder) return;
      const { ctx } = recorder;
      const samples = samplesAfter(event, ctx, handoff.after);
      // A short confirmation can overlap the quiet tail of the speaker's last
      // syllable. Keep a little context, but never trigger a turn from it.
      if (config.liveMicrophone) {
        const nearEnd = samplesAfter(event, ctx, handoff.after - 0.24);
        if (nearEnd.length > samples.length)
          handoff.lead.push(nearEnd.subarray(0, nearEnd.length - samples.length));
      }
      if (!samples.length) return;
      if (handoff.ended && stage === 'Responding…') state('Listening…');
      handoff.frames.push(samples);
      // The browser holds at most one recording locally during the handoff.
      if (handoff.frames.length > Math.ceil(30 * ctx.sampleRate / 2048)) handoff.frames.shift();
    }
    async function serviceListen(version) {
      const isFollowUp = !!handoff && (handoff.opening || config.liveMicrophone);
      if (handoff && !isFollowUp) releaseCapture();
      const graph = recorder || await openRecorder(version);
      if (!graph || version !== epoch || !active) return;
      const { ctx, node } = graph;
      const buffered = handoff?.frames || [];
      const lead = handoff?.lead || [];
      const after = handoff?.after ?? -Infinity;
      handoff = null;
      let turn, resampleAt = 0, sentBytes = 0;
      const preroll = [];
      function writePcm(frame) {
        const remaining = 30 * config.liveInputRate * 2 - sentBytes;
        if (frame.byteLength > remaining) frame = frame.slice(0, remaining);
        if (frame.byteLength >= 256) {
          turn.write(frame);
          sentBytes += frame.byteLength;
        }
        if (remaining - frame.byteLength < 256) void finish();
      }
      function streamSamples(samples) {
        const step = ctx.sampleRate / config.liveInputRate;
        const count = Math.ceil((samples.length - resampleAt) / step);
        const pcm = new DataView(new ArrayBuffer(count * 2));
        for (let i = 0; i < count; i++, resampleAt += step) {
          const value = Math.max(-1, Math.min(1, samples[Math.floor(resampleAt)]));
          pcm.setInt16(i * 2, value * (value < 0 ? 32768 : 32767), true);
        }
        resampleAt -= samples.length;
        if (pcm.byteLength < 256) return;
        if (turn) return writePcm(pcm.buffer);
        preroll.push(pcm.buffer);
        if (preroll.length > Math.ceil(0.45 * ctx.sampleRate / samples.length)) preroll.shift();
        if (!heard) return;
        if (++turns > 12) return fail('After 12 voice questions, your latest question wasn’t sent. Select Resume voice and repeat it, or type it here.');
        turn = liveTurn = liveMicrophone(config.voiceModel, bytes => {
          if (version !== epoch || !active) return;
          if (!finishing) void finish();
          streamPlayback()?.(bytes);
        }, () => {
          if (version === epoch && handoff && turn === liveTurn) {
            handoff.ended = true;
            // Overlap the next permission check with the tail of playback and
            // the final transcript. A rejection is handled before sending audio.
            handoff.policy = check(version, 'listen').catch(error => {
              if (version === epoch) fail(error);
              return false;
            });
          }
        });
        for (const frame of preroll) writePcm(frame);
        preroll.length = 0;
        clearTimeout(listenTimer);
        listenTimer = setTimeout(() => void finish(), 30000);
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
          playbackContext = ctx;
        }
        if (turn && config.loop) {
          clearTimeout(listenTimer);
          finishRecording = null;
          handoff = { after: Infinity, frames: [], lead: [] };
          node.port.onmessage = bufferFollowUp;
        } else releaseCapture();
        if (!heard) return fail('No speech was detected. Try again.');
        state(config.mode === 'voice-to-voice' ? 'Thinking…' : 'Transcribing…');
        if (turn) { turn.end(); return; }
        try {
          if (config.mode !== 'voice-to-voice' && !(await check(version, 'listen'))) return;
          if (config.mode === 'voice-to-voice') {
            if (++turns > 12) return fail('After 12 voice questions, your latest question wasn’t sent. Select Resume voice and repeat it, or type it here.');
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
          if (version === epoch && !fallback(e)) fail(e);
        }
      }
      finishRecording = finish;
      function record(samples) {
        if (version !== epoch || !active || finishing || !samples.length) return;
        if (!config.liveMicrophone) chunks.push(samples);
        frames += samples.length;
        const loud =
          Math.sqrt(
            samples.reduce((sum, n) => sum + n * n, 0) / samples.length
          ) > 0.012;
        if (loud) {
          voiced += samples.length / ctx.sampleRate;
          heard = voiced >= (config.liveMicrophone ? 0.08 : 0.25);
          silent = 0;
        } else {
          silent += samples.length / ctx.sampleRate;
          if (config.liveMicrophone && !heard && silent > 0.16) voiced = 0;
        }
        if (config.liveMicrophone) streamSamples(samples);
        const pause = config.mode !== 'voice-to-voice' ? 1.4 : voiced < 3 ? 0.72 : 0.95;
        if (!heard && frames / ctx.sampleRate >= 30)
          fail('No speech was detected. Try again.');
        else if ((heard && silent > pause && !config.providerTurnDetection) ||
                 (!config.liveMicrophone && frames / ctx.sampleRate >= 30))
          void finish();
      }
      node.port.onmessage = event => record(samplesAfter(event, ctx, after));
      state('Listening…');
      listenTimer = setTimeout(() => void finish(), 30000);
      if (config.liveMicrophone) {
        for (const samples of lead) streamSamples(samples);
      }
      for (const samples of buffered) record(samples);
    }
    async function listen(version, freshPolicy) {
      if (version !== epoch || !active) return;
      try {
        if (!(await (handoff?.policy || check(version, 'listen', freshPolicy))) || version !== epoch || !active) return;
        releasePlayback();
        if (config.mode === 'voice-to-voice' || config.listenMode === 'service') await serviceListen(version);
        else { diagnosticStage = "recognition"; browserListen(version); }
      } catch (e) {
        if (version === epoch) fail(e);
      }
    }
    async function playOpening(version, audio) {
      diagnosticStage = "playback";
      const graph = await openRecorder(version);
      if (!graph || version !== epoch) return;
      const { ctx, node } = graph;
      diagnosticStage = "playback";
      const buffer = await ctx.decodeAudioData(await audio.arrayBuffer());
      if (version !== epoch) return;
      // Use one audio clock for the greeting and the first microphone frames.
      // A short answer can arrive before the recording's trailing silence ends.
      const samples = buffer.getChannelData(0);
      let last = samples.length - 1;
      while (last >= 0 && Math.abs(samples[last]) < 0.003) last--;
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(ctx.destination);
      const start = ctx.currentTime;
      handoff = { opening: true, after: start + (last + 1) / buffer.sampleRate, ended: true, frames: [], lead: [] };
      node.port.onmessage = bufferFollowUp;
      playbackContext = ctx;
      lastSource = source;
      scheduledUntil = start + buffer.duration;
      source.start(start);
      state('Responding…');
    }
    async function start(value, freshPolicy) {
      stop();
      config = modes({ mode: 'browser', ...value, loop: true, readReplies: true });
      active = true;
      turns = 0;
      const version = epoch;
      diagnosticStage = 'policy';
      state('Starting…');
      sessionTimer = setTimeout(() => {
        if (active)
          fail('Voice paused after ten minutes. Start it again to continue.');
      }, 600000);
      const opening = config.opening?.trim();
      if (opening && config.readReplies) {
        try {
          if (!(await check(version, 'speak', freshPolicy))) return;
          let audio = null;
          if (config.mode === 'voice-to-voice' || config.speakMode === 'service') {
            diagnosticStage = 'opening';
            state('Preparing opening…');
            openingRequest = new AbortController();
            audio = await options.getOpening(openingRequest.signal);
            if (version !== epoch) return;
            openingRequest = null;
            if (config.mode === 'voice-to-voice' || config.listenMode === 'service') {
              await playOpening(version, audio);
              if (version !== epoch) return;
            }
          }
          await reply(opening, [], audio, true);
          return;
        } catch (error) {
          if (version !== epoch) return;
          openingRequest = null;
          releaseCapture();
          releasePlayback();
          if (fallback(error, opening, true)) return;
          diagnostic(error);
          options.onError?.(error.message);
        }
      }
      await listen(version, opening ? undefined : freshPolicy);
    }
    async function reply(rawText, sources, recordedAudio, opening = false) {
      const text = opening ? rawText : speakable(rawText, sources);
      if (!active) return;
      const version = epoch;
      if (!handoff) releaseCapture();
      let completed = false;
      function complete() {
        if (version !== epoch || !active || completed) return;
        completed = true;
        liveTurn = null;
        if (handoff?.after === Infinity) handoff.after = context.currentTime;
        releasePlayback();
        if (opening || config.loop) void listen(version);
        else stop();
      }
      function playbackFailed(message) {
        diagnosticStage = "playback";
        if (version !== epoch || completed) return;
        if (opening) {
          diagnostic(message);
          options.onError?.('The opening could not play.');
          complete();
        } else fail(message);
      }
      if (lastSource && playbackContext) {
        if (handoff && Number.isFinite(handoff.after)) {
          // The authenticated result has arrived. Re-arm at the last audible
          // sample, including when the final PCM block ends in silence.
          playbackTimer = setTimeout(complete, Math.max(0, handoff.after - playbackContext.currentTime) * 1000);
        } else if (playbackContext.currentTime >= scheduledUntil) complete();
        else lastSource.onended = complete;
        return;
      }
      if (config.mode === 'voice-to-voice' && !recordedAudio) return stop();
      if (!config.readReplies) return complete();
      if (!text || text.length > 8000)
        return fail(
          'This reply is too long to read aloud. Read it in the conversation.'
        );
      state('Thinking…');
      try {
        if (!recordedAudio && !(await check(version, 'speak'))) return;
        playbackTimer = setTimeout(
          () => {
            playbackFailed('Speech playback timed out.');
          },
          Math.max(120000, text.length * 100)
        );
        if (recordedAudio || config.speakMode === 'service') {
          let blob = recordedAudio;
          if (typeof blob === 'string')
            blob = new Blob([Uint8Array.from(atob(blob), c => c.charCodeAt(0))], { type: 'audio/wav' });
          if (!blob) blob = await options.synthesize(text);
          if (version !== epoch || !active) return;
          audioUrl = env.URL.createObjectURL(blob);
          const audio = new env.Audio(audioUrl);
          player = audio;
          audio.onplaying = () => { if (version === epoch) state('Responding…'); };
          audio.onended = complete;
          audio.onerror = () => playbackFailed('Audio could not play. Use Browser voice or read the reply.');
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
            utterance.onstart = () => { if (version === epoch) state('Responding…'); };
            utterance.onend = next;
            utterance.onerror = () => playbackFailed('Read-aloud stopped. Try again.');
            env.speechSynthesis.speak(utterance);
          };
          next();
        }
      } catch (e) {
        if (version === epoch && !fallback(e, text, opening)) playbackFailed(e);
      }
    }
    async function read(text, value, sources, recordedAudio) {
      stop();
      config = modes({ mode: 'browser', ...value, readReplies: true, loop: false });
      active = true;
      await reply(text, sources, recordedAudio);
    }
    const hidden = () => {
      if (env.document?.hidden && active) stop("Voice paused when you left this tab.");
    };
    env.document?.addEventListener('visibilitychange', hidden);
    return {
      start,
      fallback,
      streamPlayback,
      stop,
      reply,
      read,
      wait() {
        if (active) {
          ++epoch;
          openingRequest?.abort();
          openingRequest = null;
          if (handoff || player || env.speechSynthesis?.speaking) releasePlayback();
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
  return { createVoiceController, speakable, pickVoice, readVoiceStream, fetchVoiceOpening };
});
