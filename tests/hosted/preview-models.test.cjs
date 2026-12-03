const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function createElement(id, opts = {}) {
  const listeners = {};
  return {
    id,
    value: opts.value || '',
    checked: !!opts.checked,
    hidden: false,
    disabled: false,
    textContent: '',
    options: opts.options || [],
    listeners,
    addEventListener(event, fn) {
      (listeners[event] ||= []).push(fn);
    },
    dispatch(event) {
      if (typeof this['on' + event] === 'function') this['on' + event]({ target: this });
      for (const fn of listeners[event] || []) fn({ target: this });
    },
    querySelectorAll(selector) {
      if (selector === '[id]') return opts.idNodes || [];
      if (selector === 'input[type="radio"]') return opts.radios || [];
      return [];
    },
  };
}

function setupStudioVoice(configOverrides = {}) {
  const nodes = new Map();
  const makeOpt = (value, disabled = false) => ({ value, disabled });

  const voiceModeRadios = ['browser', 'stt-llm-tts', 'voice-to-voice'].map((value) => {
    const r = createElement('', { value });
    r.name = 'voice-mode';
    return r;
  });

  const voiceModelSelect = createElement('voice-model', {
    options: [makeOpt(''), makeOpt('gemini-3.8-live', true), makeOpt('gpt-realtime-2.1', true)],
  });
  const listenProvider = createElement('voice-listen-provider', {
    value: 'default',
    options: [makeOpt('default'), makeOpt('openai'), makeOpt('aws')],
  });
  const speakProvider = createElement('voice-speak-provider', {
    value: 'default',
    options: [makeOpt('default'), makeOpt('openai'), makeOpt('aws')],
  });
  const voiceFunding = createElement('voice-funding', {
    value: 'default',
    options: [makeOpt('default'), makeOpt('organization'), makeOpt('creator')],
  });
  const voicePersona = createElement('voice-persona', {
    value: 'neutral',
    options: [makeOpt('neutral'), makeOpt('feminine'), makeOpt('masculine')],
  });

  const idNodes = [
    createElement('voice-enabled', { checked: true }),
    createElement('voice-settings-body'),
    createElement('voice-legacy-mix'),
    createElement('voice-pipeline-options'),
    createElement('voice-service-status'),
    listenProvider,
    speakProvider,
    createElement('voice-live-options'),
    createElement('voice-live-status'),
    voiceFunding,
    voiceModelSelect,
    createElement('voice-thinking-label'),
    createElement('voice-thinking'),
    createElement('voice-billing-status'),
    voicePersona,
  ];
  for (const n of idNodes) nodes.set(n.id, n);

  const authorVoicePanel = createElement('author-voice-panel', {
    idNodes,
    radios: voiceModeRadios,
  });

  nodes.set('model', createElement('model', {
    value: 'gpt-6.1-terra',
    options: [makeOpt('gpt-6.1-terra'), makeOpt('gpt-6-luna')],
  }));
  nodes.set('preview-model', createElement('preview-model', {
    value: 'gpt-6.1-terra',
    options: [makeOpt('gpt-6.1-terra'), makeOpt('gpt-6-luna')],
  }));
  nodes.set('preview-voice-mode', createElement('preview-voice-mode', {
    value: 'browser',
    options: [
      makeOpt('off'),
      makeOpt('browser'),
      makeOpt('stt-llm-tts', true),
      makeOpt('voice:gemini-3.8-live', true),
      makeOpt('voice:gpt-realtime-2.1', true),
      makeOpt(''),
      makeOpt('legacy'),
    ],
  }));

  const previewPolicies = [];
  let stopCount = 0;
  let dirtyCount = 0;

  const context = {
    $: (id) => nodes.get(id),
    authorVoicePanel,
    setAuthorVoicePolicy: null,
    syncPreviewVoicePolicy: null,
    markDirty: () => { dirtyCount++; },
    previewVoice: {
      stop: () => { stopCount++; },
      setPolicy: (p) => { previewPolicies.push(p); },
    },
    api: async () => ({}),
  };

  const source = fs.readFileSync('asklit/hosted/static/studio.js', 'utf8');
  const voicePanelFn = source.slice(
    source.indexOf('function configureVoicePanel('),
    source.indexOf('$("model").addEventListener(')
  );
  const modelSyncBlock = source.slice(
    source.indexOf('$("model").addEventListener('),
    source.indexOf('async function openBot(')
  );
  vm.createContext(context);
  vm.runInContext(voicePanelFn + '\n' + modelSyncBlock, context);

  const bot = {
    id: 'bot-1',
    config: {
      voice_enabled: true,
      voice_mode: 'browser',
      voice_listen: 'browser',
      voice_speak: 'browser',
      voice_model: null,
      voice_funding: 'default',
      voice_persona: 'neutral',
      voice_listen_provider: 'default',
      voice_speak_provider: 'default',
      ...configOverrides,
    },
  };
  const readAuthorVoice = context.configureVoicePanel(authorVoicePanel, bot);

  return {
    nodes,
    voiceModeRadios,
    authorVoicePanel,
    context,
    readAuthorVoice,
    previewPolicies,
    getStopCount: () => stopCount,
    getDirtyCount: () => dirtyCount,
  };
}

test('text model selector syncs two-way between Preview and Settings', () => {
  const ui = setupStudioVoice();
  ui.nodes.get('preview-model').value = 'gpt-6-luna';
  ui.nodes.get('preview-model').dispatch('change');
  assert.equal(ui.nodes.get('model').value, 'gpt-6-luna');
  assert.equal(ui.getDirtyCount(), 1);

  ui.nodes.get('model').value = 'gpt-6.1-terra';
  ui.nodes.get('model').dispatch('change');
  assert.equal(ui.nodes.get('preview-model').value, 'gpt-6.1-terra');
});

test('policy loading enables allowed voice options while keeping disallowed ones disabled', () => {
  const ui = setupStudioVoice();
  ui.context.setAuthorVoicePolicy({
    browser: true,
    paid: true,
    paid_stt: true,
    paid_tts: true,
    pilot_choices: {
      default: ['gemini-3.8-live'],
      organization: ['gemini-3.8-live', 'gpt-realtime-2.1'],
      creator: [],
    },
    providers: { listen: ['openai'], speak: ['aws'] },
    organization_voice_billing: false,
  });

  const opts = new Map(ui.nodes.get('preview-voice-mode').options.map((o) => [o.value, o]));
  assert.equal(opts.get('stt-llm-tts').disabled, false);
  assert.equal(opts.get('voice:gemini-3.8-live').disabled, false);
  assert.equal(opts.get('voice:gpt-realtime-2.1').disabled, true);
});

test('picking voice-to-voice, stt-llm-tts, browser, and off on Preview updates Settings and policy', () => {
  const ui = setupStudioVoice();
  const basePolicy = {
    browser: true,
    paid: true,
    paid_stt: true,
    paid_tts: true,
    pilot_choices: {
      default: ['gemini-3.8-live', 'gpt-realtime-2.1'],
      organization: [],
      creator: [],
    },
    providers: { listen: ['openai'], speak: ['openai'] },
    organization_voice_billing: false,
  };
  ui.context.setAuthorVoicePolicy(basePolicy);

  const previewSelect = ui.nodes.get('preview-voice-mode');

  // 1. Pick voice:gemini-3.8-live
  previewSelect.value = 'voice:gemini-3.8-live';
  previewSelect.dispatch('change');
  assert.equal(ui.getStopCount(), 1);
  assert.equal(ui.getDirtyCount(), 1);
  assert.equal(ui.nodes.get('voice-enabled').checked, true);
  assert.equal(ui.voiceModeRadios.find((r) => r.value === 'voice-to-voice').checked, true);
  assert.equal(ui.nodes.get('voice-model').value, 'gemini-3.8-live');
  assert.deepEqual(
    {
      enabled: ui.previewPolicies.at(-1).enabled,
      voice_model: ui.previewPolicies.at(-1).voice_model,
      listen_mode: ui.previewPolicies.at(-1).listen_mode,
      speak_mode: ui.previewPolicies.at(-1).speak_mode,
    },
    {
      enabled: true,
      voice_model: 'gemini-3.8-live',
      listen_mode: 'voice-to-voice',
      speak_mode: 'voice-to-voice',
    }
  );
  let saved = ui.readAuthorVoice();
  assert.equal(saved.voice_enabled, true);
  assert.equal(saved.voice_mode, 'voice-to-voice');
  assert.equal(saved.voice_model, 'gemini-3.8-live');

  // 2. Pick stt-llm-tts
  previewSelect.value = 'stt-llm-tts';
  previewSelect.dispatch('change');
  assert.equal(ui.voiceModeRadios.find((r) => r.value === 'stt-llm-tts').checked, true);
  assert.equal(ui.previewPolicies.at(-1).listen_mode, 'service');
  assert.equal(ui.previewPolicies.at(-1).speak_mode, 'service');
  assert.equal(ui.previewPolicies.at(-1).voice_model, null);
  saved = ui.readAuthorVoice();
  assert.equal(saved.voice_mode, 'stt-llm-tts');
  assert.equal(saved.voice_listen, 'service');
  assert.equal(saved.voice_speak, 'service');
  assert.equal(saved.voice_model, null);

  // 3. Pick browser
  previewSelect.value = 'browser';
  previewSelect.dispatch('change');
  assert.equal(ui.voiceModeRadios.find((r) => r.value === 'browser').checked, true);
  assert.equal(ui.previewPolicies.at(-1).listen_mode, 'browser');
  assert.equal(ui.previewPolicies.at(-1).speak_mode, 'browser');
  saved = ui.readAuthorVoice();
  assert.equal(saved.voice_mode, 'browser');
  assert.equal(saved.voice_listen, 'browser');
  assert.equal(saved.voice_speak, 'browser');

  // 4. Pick off
  previewSelect.value = 'off';
  previewSelect.dispatch('change');
  assert.equal(ui.nodes.get('voice-enabled').checked, false);
  assert.equal(ui.previewPolicies.at(-1).enabled, false);
  saved = ui.readAuthorVoice();
  assert.equal(saved.voice_enabled, false);
});

test('changing Settings voice controls updates Preview selector value and disabled options', () => {
  const ui = setupStudioVoice();
  ui.context.setAuthorVoicePolicy({
    browser: true,
    paid: false,
    paid_stt: false,
    paid_tts: false,
    pilot_choices: {
      default: ['gemini-3.8-live'],
      organization: ['gpt-realtime-2.1'],
      creator: [],
    },
    providers: { listen: [], speak: [] },
    organization_voice_billing: false,
  });

  const previewSelect = ui.nodes.get('preview-voice-mode');
  const opts = () => new Map(previewSelect.options.map((o) => [o.value, o]));

  // Switch Settings to voice-to-voice + gemini-3.8-live
  for (const r of ui.voiceModeRadios) r.checked = r.value === 'voice-to-voice';
  ui.nodes.get('voice-model').value = 'gemini-3.8-live';
  ui.authorVoicePanel.dispatch('change');
  assert.equal(previewSelect.value, 'voice:gemini-3.8-live');

  // Change funding to organization -> gpt-realtime-2.1 enabled, gemini-3.8-live disabled
  ui.nodes.get('voice-funding').value = 'organization';
  ui.authorVoicePanel.dispatch('change');
  assert.equal(opts().get('voice:gpt-realtime-2.1').disabled, false);
  assert.equal(opts().get('voice:gemini-3.8-live').disabled, true);

  // Turn voice off in Settings
  ui.nodes.get('voice-enabled').checked = false;
  ui.authorVoicePanel.dispatch('change');
  assert.equal(previewSelect.value, 'off');
});

test('legacy mixed voice mode shows legacy on Preview until a new mode is picked', () => {
  const ui = setupStudioVoice({
    voice_mode: null,
    voice_listen: 'service',
    voice_speak: 'browser',
    voice_model: null,
  });
  ui.context.setAuthorVoicePolicy({
    browser: true,
    paid: true,
    paid_stt: true,
    paid_tts: false,
    pilot_choices: { default: [], organization: [], creator: [] },
    providers: { listen: ['openai'], speak: [] },
    organization_voice_billing: false,
  });

  const previewSelect = ui.nodes.get('preview-voice-mode');
  assert.equal(previewSelect.value, 'legacy');

  previewSelect.value = 'browser';
  previewSelect.dispatch('change');
  assert.equal(previewSelect.value, 'browser');
  const saved = ui.readAuthorVoice();
  assert.equal(saved.voice_mode, 'browser');
  assert.equal(saved.voice_listen, 'browser');
  assert.equal(saved.voice_speak, 'browser');
});

test('Voice-to-voice shows paid-voice warning for hosted billing when disabled and hides it for BYO keys', () => {
  const ui = setupStudioVoice();
  const basePolicy = {
    browser: true,
    paid: false,
    paid_stt: false,
    paid_tts: false,
    paid_voice_enabled: false,
    pilot_choices: {
      default: [],
      organization: ['gemini-3.8-live'],
      creator: ['gpt-realtime-2.1'],
    },
    providers: { listen: [], speak: [] },
    organization_voice_billing: false,
  };
  ui.context.setAuthorVoicePolicy(basePolicy);
  assert.equal(ui.nodes.get('voice-live-status').hidden, false);

  ui.nodes.get('voice-funding').value = 'organization';
  ui.authorVoicePanel.dispatch('change');
  assert.equal(ui.nodes.get('voice-live-status').hidden, true);

  ui.nodes.get('voice-funding').value = 'creator';
  ui.authorVoicePanel.dispatch('change');
  assert.equal(ui.nodes.get('voice-live-status').hidden, true);

  ui.nodes.get('voice-funding').value = 'default';
  ui.context.setAuthorVoicePolicy({
    ...basePolicy,
    paid_voice_enabled: true,
    pilot_choices: { ...basePolicy.pilot_choices, default: ['gemini-3.8-live'] },
  });
  assert.equal(ui.nodes.get('voice-live-status').hidden, true);
});
