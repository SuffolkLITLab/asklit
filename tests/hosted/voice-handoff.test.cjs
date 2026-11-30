const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createVoiceController } = require('../../asklit/hosted/static/voice.js');

function microphone(t) {
  let port, clock = 0, captures = 0, releases = 0, turns = 0, checks = 0, authorize;
  const states = [];
  const track = { stop: () => releases++ };
  const graphNode = () => ({ connect() {}, disconnect() {} });
  const policy = { voice_model: 'amazon-nova-2.5-sonic' };
  const voice = createVoiceController({
    env: {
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
    onState({ stage }) { states.push(stage); },
    onError: message => assert.fail(message),
  });
  t.after(voice.stop);
  return {
    voice, states,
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
