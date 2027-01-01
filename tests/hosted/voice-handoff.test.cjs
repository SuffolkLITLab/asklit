const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createVoiceController } = require('../../asklit/hosted/static/voice.js');

function microphone(t, allowFailure = false, policyOverrides = {}) {
  let port, clock = 0, captures = 0, releases = 0, turns = 0, checks = 0, authorize;
  const states = [], fullStates = [], errors = [];
  let onVisibility;
  const document = { hidden: false, addEventListener: (_, fn) => { onVisibility = fn; }, removeEventListener() {} };
  const track = { stop: () => releases++ };
  const graphNode = () => ({ connect() {}, disconnect() {} });
  const policy = { voice_model: 'amazon-nova-2.5-sonic', ...policyOverrides };
  const voice = createVoiceController({
    env: {
      document,
      navigator: { mediaDevices: { getUserMedia: async () => {
        captures++;
        return { getTracks: () => [track] };
      } } },
      AudioContext: class {
        get sampleRate() { return 16000; }
        get currentTime() { return clock; }
        audioWorklet = { addModule: async () => {} };
        async resume() {}
        async close() {}
        createMediaStreamSource = graphNode;
        createBufferSource = () => ({ ...graphNode(), start() {} });
        createBuffer(_, size, rate) {
          return { sampleRate: rate, duration: size / rate, getChannelData: () => new Float32Array(size) };
        }
      },
      AudioWorkletNode: class {
        constructor() { return { ...graphNode(), port: port = {} }; }
      },
    },
    getPolicy() {
      if (++checks === 1) return policy;
      return new Promise(resolve => { authorize = () => resolve(policy); });
    },
    onLive() { turns++; },
    onState(state) { states.push(state.stage); fullStates.push(state); },
    onError: message => allowFailure ? errors.push(message) : assert.fail(message),
  });
  t.after(voice.stop);
  return {
    voice, states, fullStates, errors,
    hide() { document.hidden = true; onVisibility(); },
    start: () => voice.start({ mode: 'voice-to-voice', loop: true }),
    frame(level = 0) {
      const samples = new Float32Array(2048).fill(level);
      clock += samples.length / 16000;
      port.onmessage?.({ data: { samples, endTime: clock } });
    },
    play() {
      // The final 120 ms of this 200 ms output chunk are silent.
      const pcm = new Int16Array(4800);
      pcm.fill(10000, 0, 1920);
      voice.streamPlayback()(new Uint8Array(pcm.buffer));
    },
    async policyPending() { await new Promise(resolve => setTimeout(resolve, 5)); },
    async rearm() {
      if (!authorize) await this.policyPending();
      authorize();
      await new Promise(resolve => setImmediate(resolve));
    },
    counts: () => [captures, releases, turns],
  };
}

test('Nova retains a short follow-up through trailing silence, a late transcript and a policy check', async t => {
  const mic = microphone(t);
  await mic.start();
  mic.frame(0.25);
  await mic.voice.finish();
  mic.play();
  mic.frame();
  mic.frame(); // Playback has reached its silent tail.
  mic.frame(0.2); // The entire follow-up precedes the transcript.
  for (let i = 0; i < 12; i++) mic.frame();
  await mic.voice.reply('First answer');
  assert.deepEqual(mic.counts(), [1, 0, 1]);
  assert.deepEqual(mic.states.slice(-3), ['Listening…', 'Thinking…', 'Responding…']);
  await mic.rearm();
  assert.deepEqual(mic.counts(), [1, 0, 2]);
  mic.voice.stop();
  assert.deepEqual(mic.counts(), [1, 1, 2]);
});

test('speech heard during a pause within the reply never opens a paid turn', async t => {
  const mic = microphone(t);
  await mic.start();
  mic.frame(0.25);
  await mic.voice.finish();
  mic.play();
  for (let i = 0; i < 6; i++) mic.frame(0.2);
  mic.play(); // Nova resumes speaking after an underrun.
  for (let i = 0; i < 8; i++) mic.frame();
  await mic.voice.reply('Complete answer');
  await mic.rearm();
  for (let i = 0; i < 100; i++) mic.frame();
  assert.deepEqual(mic.counts(), [1, 0, 1]);
  mic.frame(0.2);
  assert.deepEqual(mic.counts(), [1, 0, 2]);
});

test('Stop discards buffered speech while the next policy check is pending', async t => {
  const mic = microphone(t);
  await mic.start();
  mic.frame(0.25);
  await mic.voice.finish();
  mic.play();
  for (let i = 0; i < 5; i++) mic.frame(0.2);
  await mic.voice.reply('Done');
  await mic.policyPending();
  mic.voice.stop();
  await mic.rearm();
  assert.deepEqual(mic.counts(), [1, 1, 1]);
});

test('stopping while the opening is being generated never starts playback or capture', async () => {
  let loaded, signal;
  let started = false;
  const voice = createVoiceController({
    env: {},
    getPolicy: async () => ({ voice_model: 'amazon-nova-2.5-sonic' }),
    getOpening(abortSignal) {
      signal = abortSignal;
      return new Promise(resolve => { loaded = resolve; });
    },
    onState({ stage }) { if (stage === 'Listening…' || stage === 'Responding…') started = true; },
    onError: message => assert.fail(message),
  });
  const pending = voice.start({ mode: 'voice-to-voice', opening: 'Hello.' });
  await new Promise(resolve => setImmediate(resolve));
  voice.stop();
  assert.equal(signal.aborted, true);
  loaded(new Blob());
  await pending;
  assert.equal(started, false);
});

test('a browser greeting finishes before listening with legacy settings', async t => {
  let spoken, listens = 0;
  const voice = createVoiceController({
    env: {
      SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
      speechSynthesis: { cancel() {}, getVoices: () => [], speak(value) { spoken = value; } },
      SpeechRecognition: class { start() { listens++; } abort() {} },
      navigator: { language: 'en-US' },
    },
    onError: message => assert.fail(message),
  });
  t.after(voice.stop);
  await voice.start({ mode: 'browser', loop: false, opening: 'Open Intake.pdf to begin.' });
  assert.equal(spoken.text, 'Open Intake.pdf to begin.');
  assert.equal(listens, 0);
  spoken.onend();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(listens, 1);
});

test('a capped greeting switches to native speech for the opening and subsequent turns', async t => {
  const tick = () => new Promise(resolve => setImmediate(resolve));
  const warnings = [], spoken = [], transcripts = [], recognizers = [];
  let paidRequests = 0;
  const voice = createVoiceController({
    env: {
      navigator: { language: 'en-US' },
      SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
      speechSynthesis: { cancel() {}, getVoices: () => [], speak(value) { spoken.push(value); } },
      SpeechRecognition: class { start() { recognizers.push(this); } abort() {} },
    },
    getPolicy: async () => ({ voice_model: 'amazon-nova-2.5-sonic' }),
    async getOpening() {
      paidRequests++;
      throw Object.assign(new Error('Daily limit reached.'), { code: 'speech_allowance_reached' });
    },
    onTranscript(text, auto) { transcripts.push([text, auto]); },
    onError: message => warnings.push(message),
  });
  t.after(voice.stop);
  await voice.start({ mode: 'voice-to-voice', loop: true, opening: 'Welcome.' });
  await tick();
  assert.equal(spoken[0].text, 'Welcome.');
  spoken[0].onend();
  await tick();
  recognizers[0].onresult({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: 'Hello' } }] });
  recognizers[0].onend();
  assert.deepEqual(transcripts, [['Hello', true]]);
  await voice.reply('How can I help?');
  assert.equal(spoken[1].text, 'How can I help?');
  spoken[1].onend();
  await tick();
  assert.equal(recognizers.length, 2);
  assert.equal(paidRequests, 1);
  assert.match(warnings.join(' '), /Switched to browser voice/);
});

test('the quota fallback explains when native recognition is unavailable', async t => {
  const warnings = [];
  const voice = createVoiceController({
    env: {}, onError: message => warnings.push(message),
    getPolicy: async () => ({ voice_model: 'amazon-nova-2.5-sonic' }),
    async getOpening() { throw Object.assign(new Error('Daily limit reached.'), { code: 'speech_allowance_reached' }); },
  });
  t.after(voice.stop);
  await voice.start({ mode: 'voice-to-voice', opening: 'Welcome.' });
  assert.equal(voice.isActive(), false);
  assert.match(warnings.join(' '), /Daily limit reached.*type your message/);
});

test('a brief pause within a short phrase keeps the same microphone turn open', async t => {
  const mic = microphone(t);
  await mic.start();
  mic.frame(0.2);
  for (let i = 0; i < 5; i++) mic.frame(); // A 640 ms hesitation.
  assert.equal(mic.states.at(-1), 'Listening…');
  mic.frame(0.2);
  for (let i = 0; i < 6; i++) mic.frame();
  assert.equal(mic.states.at(-1), 'Thinking…');
  assert.deepEqual(mic.counts(), [1, 0, 1]);
});

test('browser conversation sends speech directly, reads replies and resumes listening', async t => {
  const recognizers = [], spoken = [], transcripts = [], states = [];
  const voice = createVoiceController({
    env: {
      navigator: { language: 'en-US' },
      SpeechRecognition: class { start() { recognizers.push(this); } abort() {} },
      SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
      speechSynthesis: { cancel() {}, getVoices: () => [], speak(value) { spoken.push(value); } },
    },
    onTranscript(text, auto) { transcripts.push([text, auto]); },
    onState(state) { states.push(state); },
    onError: message => assert.fail(message),
  });
  t.after(voice.stop);
  // Legacy dictation settings must not restore an editable review step.
  await voice.start({ mode: 'browser', loop: false, readReplies: false });
  const rec = recognizers[0];
  rec.onresult({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: 'My question' } }] });
  rec.onend();
  assert.deepEqual(transcripts, [['My question', true]]);
  assert.equal(states.at(-1).stage, 'Thinking…');
  await voice.reply('My answer');
  assert.equal(spoken[0].text, 'My answer');
  spoken[0].onstart();
  assert.equal(states.at(-1).stage, 'Responding…');
  spoken[0].onend();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(recognizers.length, 2);
  assert.equal(states.at(-1).stage, 'Listening…');
  voice.stop();
  assert.equal(states.at(-1).active, false);
});

test('microphone permission failure reports its stage without preventing cleanup', async t => {
  const diagnostics = [], errors = [];
  const voice = createVoiceController({
    env: {
      AudioContext: class {}, AudioWorkletNode: class {},
      navigator: { mediaDevices: { getUserMedia: async () => { throw new DOMException('private browser detail', 'NotAllowedError'); } } },
    },
    getPolicy: () => ({ voice_model: 'gemini-3.8-live' }),
    onDiagnostic: (stage, error) => diagnostics.push([stage, error.name]),
    onError: message => errors.push(message),
  });
  t.after(voice.stop);
  await voice.start({ mode: 'voice-to-voice' });
  assert.deepEqual(diagnostics, [['microphone', 'NotAllowedError']]);
  assert.equal(errors.length, 1);
  assert.equal(voice.isActive(), false);
});


test('silence gets thirty seconds, then leaves a persistent mic-off state without a prose error', async t => {
  const mic = microphone(t, true);
  await mic.start();
  for (let i = 0; i < 100; i++) mic.frame(); // Past the old ten-second cutoff.
  assert.equal(mic.voice.isActive(), true);
  for (let i = 0; i < 135; i++) mic.frame();
  assert.equal(mic.voice.isActive(), false);
  assert.equal(mic.fullStates.at(-1).stage, 'Paused');
  assert.match(mic.fullStates.at(-1).stopReason, /No speech/);
  assert.deepEqual(mic.errors, []);
  await mic.voice.start({ mode: 'voice-to-voice' }, { voice_model: 'amazon-nova-2.5-sonic' });
  assert.equal(mic.fullStates.at(-1).stopReason, '');
  assert.equal(mic.voice.isActive(), true);
});

test('switching tabs leaves an explicit mic-off state', async t => {
  const mic = microphone(t);
  await mic.start();
  mic.hide();
  assert.equal(mic.voice.isActive(), false);
  assert.equal(mic.fullStates.at(-1).stage, 'Paused');
  assert.match(mic.fullStates.at(-1).stopReason, /left this tab/);
  mic.voice.stop();
  assert.equal(mic.fullStates.at(-1).stopReason, '');
});

for (const model of ['gemini-3.8-live', 'gpt-realtime-2.1']) for (const native of [false, true]) {
  test(`${model} provider detection ${native ? 'keeps pauses open until Done' : 'retains the existing cutoff'}`, async t => {
    const mic = microphone(t, false, { voice_model: model, live_input_rate: model === 'gpt-realtime-2.1' ? 24000 : 16000,
      ...(native ? { turn_detection: 'provider' } : {}) });
    await mic.start();
    mic.frame(0.2);
    for (let i = 0; i < 32; i++) mic.frame();
    assert.equal(mic.states.at(-1), native ? 'Listening…' : 'Thinking…');
    if (native) {
      mic.frame(0.2);
      await mic.voice.finish();
      assert.equal(mic.states.at(-1), 'Thinking…');
    }
    assert.deepEqual(mic.counts(), [1, 0, 1]);
  });
}

// A voice loop is a local microphone session. The conversation callbacks remain usable after it pauses.
for (const [surface, controller] of [
  ['hosted', createVoiceController],
  ['Next.js', require('../../integrations/nextjs/asklitVoice.js').createVoiceController],
]) {
  test(`${surface}: the voice pause can resume without starting a new conversation`, async t => {
    const recognizers = [], spoken = [], questions = [], states = [], errors = [];
    const tick = () => new Promise(resolve => setImmediate(resolve));
    const voice = controller({
      env: {
        navigator: { language: 'en-US' },
        SpeechRecognition: class { start() { recognizers.push(this); } abort() {} },
        SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
        speechSynthesis: { cancel() {}, getVoices: () => [], speak(value) { spoken.push(value); } },
      },
      onTranscript(text) { questions.push(text); },
      onState(state) { states.push(state); },
      onError(message) { errors.push(message); },
    });
    t.after(() => voice.stop());
    async function say(text) {
      const rec = recognizers.at(-1);
      rec.onresult({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: text } }] });
      rec.onend();
      await tick();
    }
    const config = { mode: 'browser', loop: true, readReplies: true };
    await voice.start(config);
    for (let i = 1; i <= 12; i++) {
      await say(`Question ${i}`);
      assert.equal(questions.length, i);
      await voice.reply(`Answer ${i}`);
      spoken.at(-1).onend();
      await tick();
    }
    await say('Question 13');
    assert.equal(questions.length, 12);
    assert.equal(voice.isActive(), false);
    const expected = 'After 12 voice questions, your latest question wasn’t sent. Select Resume voice and repeat it, or type it here.';
    assert.equal(states.at(-1).stopReason, expected);
    assert.deepEqual(errors, [expected]);
    await voice.start(config);
    await say('Question 13');
    assert.deepEqual(questions, Array.from({ length: 13 }, (_, i) => `Question ${i + 1}`));
    assert.equal(voice.isActive(), true);
    assert.equal(states.at(-1).stopReason, '');
    assert.equal(errors.length, 1);
  });
}

for (const [surface, controller] of [
  ['hosted', createVoiceController],
  ['Next.js', require('../../integrations/nextjs/asklitVoice.js').createVoiceController],
]) for (const live of [true, false]) {
  test(`${surface}: ${live ? 'streaming' : 'batch'} voice can resume after the local pause`, async t => {
    let port, clock = 0, sent = 0, micStops = 0;
    const states = [], errors = [];
    const node = () => ({ connect() {}, disconnect() {} });
    const tick = () => new Promise(resolve => setImmediate(resolve));
    const policy = { voice_model: 'gemini-3.8-live', ...(live ? { live_input_rate: 16000 } : {}) };
    const voice = controller({
      env: {
        navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => micStops++ }] }) } },
        AudioContext: class {
          get sampleRate() { return 16000; }
          get currentTime() { return clock; }
          audioWorklet = { addModule: async () => {} };
          async resume() {}
          async close() {}
          createMediaStreamSource = node;
          createBufferSource = () => ({ ...node(), start() {} });
          createBuffer(_, size, rate) {
            return { sampleRate: rate, duration: size / rate, getChannelData: () => new Float32Array(size) };
          }
        },
        AudioWorkletNode: class { constructor() { return { ...node(), port: port = {} }; } },
        Audio: class {
          async play() { this.onplaying?.(); this.onended?.(); }
          pause() {}
        },
        URL: { createObjectURL: () => 'blob:synthetic', revokeObjectURL() {} },
      },
      getPolicy: async () => policy,
      ...(live ? { onLive: () => { sent++; } } : { onAudio: () => { sent++; } }),
      onState: state => states.push(state),
      onError: message => errors.push(message),
    });
    t.after(() => voice.stop());
    function frame(level = 0) {
      const samples = new Float32Array(2048).fill(level);
      clock += samples.length / 16000;
      port.onmessage?.({ data: { samples, endTime: clock } });
    }
    const config = { mode: 'voice-to-voice', loop: true };
    async function speak() {
      for (let j = 0; j < 3; j++) frame(0.25);
      await voice.finish();
      await tick();
    }
    async function respond() {
      if (live) {
        const pcm = new Int16Array(4800);
        pcm.fill(10000, 0, 1920);
        voice.streamPlayback()(new Uint8Array(pcm.buffer));
        for (let j = 0; j < 3; j++) frame();
        await voice.reply('Mock answer');
      } else {
        await voice.reply('Mock answer', [], new Blob(['synthetic'], { type: 'audio/wav' }));
      }
      await new Promise(resolve => setTimeout(resolve, 5));
      await tick();
    }
    await voice.start(config, policy);
    for (let i = 1; i <= 12; i++) {
      await speak();
      assert.equal(sent, i);
      await respond();
      assert.equal(voice.isActive(), true);
    }
    await speak();
    assert.equal(sent, 12);
    assert.equal(voice.isActive(), false);
    assert.equal(errors.length, 1);
    assert.match(states.at(-1).stopReason, /latest question wasn’t sent/);
    assert.ok(micStops > 0);
    await voice.start(config, policy);
    await speak();
    assert.equal(sent, 13);
    assert.equal(voice.isActive(), true);
    assert.equal(states.at(-1).stopReason, '');
    assert.equal(errors.length, 1);
  });
}
