const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setupVoiceUi() {
  let activeElement = null;
  let prependCount = 0;
  let insertCount = 0;

  function makeNode(id) {
    const node = {
      id,
      hidden: false,
      disabled: false,
      textContent: '',
      value: '',
      dataset: {},
      tabIndex: 0,
      parentNode: null,
      nextSibling: null,
      children: [],
      attributes: {},
      classList: { toggle() {} },
      closest() { return makeNode('details'); },
      setAttribute(k, v) { this.attributes[k] = v; },
      focus() { activeElement = this; },
      prepend(child) {
        prependCount++;
        child.parentNode = this;
        if (!this.children.includes(child)) this.children.unshift(child);
      },
      insertBefore(child) {
        insertCount++;
        child.parentNode = this;
        if (!this.children.includes(child)) this.children.push(child);
      },
    };
    return node;
  }

  const toggleHome = makeNode('composer-actions');
  const toggleNext = makeNode('preview-submit');
  const toggle = makeNode('preview-voice-toggle');
  toggle.parentNode = toggleHome;
  toggle.nextSibling = toggleNext;

  const panelActions = makeNode('panel-actions');
  const typeBtn = makeNode('preview-voice-type');
  typeBtn.parentNode = panelActions;

  const langSelect = makeNode('preview-voice-lang');
  const langDetails = makeNode('voice-options-details');
  langSelect.closest = () => langDetails;

  const nodes = new Map([
    ['preview', makeNode('preview')],
    ['preview-voice-toggle', toggle],
    ['preview-voice-type', typeBtn],
    ['preview-voice-lang', langSelect],
    ['preview-voice-panel', makeNode('preview-voice-panel')],
    ['preview-voice-play', makeNode('preview-voice-play')],
    ['preview-voice-label', makeNode('preview-voice-label')],
    ['preview-voice-activity', makeNode('preview-voice-activity')],
    ['preview-voice-status', makeNode('preview-voice-status')],
    ['preview-voice-finish', makeNode('preview-voice-finish')],
    ['preview-voice-hint', makeNode('preview-voice-hint')],
    ['preview-starters', makeNode('preview-starters')],
  ]);

  let onState = null;
  const document = {
    get activeElement() { return activeElement; },
    getElementById(id) { return nodes.get(id) || null; },
  };
  const context = {
    document,
    navigator: { language: 'en-US' },
    setInterval: () => 0,
    clearInterval: () => {},
    window: { addEventListener() {} },
    AskLitVoice: {
      createVoiceController(cfg) {
        onState = cfg.onState;
        return {
          stop() {},
          start() {},
          destroy() {},
          wait() {},
          fallback() { return false; },
          streamPlayback() { return null; },
          reply() { return Promise.resolve(); },
        };
      },
    },
  };
  const source = fs.readFileSync('asklit/hosted/static/voice-ui.js', 'utf8');
  vm.createContext(context);
  vm.runInContext(source, context);
  const panel = context.mountVoicePanel('preview', {
    opening: () => '',
    getPolicy: async () => ({ browser: true }),
    getOpening: async () => null,
    transcribe: async () => '',
    synthesize: async () => null,
    onTranscript: async () => {},
    onAudio: async () => {},
    onLive: async () => {},
    onError: () => {},
  });
  return {
    panel, nodes, toggle,
    toggleHome,
    panelActions,
    triggerState: (state) => onState(state),
    getActiveElement: () => activeElement,
    counts: () => ({ prependCount, insertCount }),
  };
}

test('voice-ui keeps toggle focus when moving between composer and voice panel and avoids duplicate DOM moves', () => {
  const ui = setupVoiceUi();
  ui.toggle.focus();
  assert.equal(ui.getActiveElement(), ui.toggle);

  ui.triggerState({ active: true, stage: 'Listening…', stopReason: '', canFinish: false, browserFallback: false });
  assert.equal(ui.toggle.parentNode, ui.panelActions);
  assert.equal(ui.getActiveElement(), ui.toggle);
  assert.equal(ui.counts().prependCount, 1);

  ui.triggerState({ active: true, stage: 'Thinking…', stopReason: '', canFinish: false, browserFallback: false });
  ui.triggerState({ active: true, stage: 'Responding…', stopReason: '', canFinish: false, browserFallback: false });
  assert.equal(ui.counts().prependCount, 1);

  ui.triggerState({ active: false, stage: '', stopReason: 'Ended', canFinish: false, browserFallback: false });
  assert.equal(ui.toggle.parentNode, ui.toggleHome);
  assert.equal(ui.getActiveElement(), ui.toggle);
  assert.equal(ui.counts().insertCount, 1);
});

test('guided replies cannot replay the previous paid voice turn', async () => {
  const {panel, nodes} = setupVoiceUi();
  panel.setPolicy({speak_mode: 'service'});
  panel.setAnswer('Previous answer', 'previous-id');
  await panel.guidedReply('Current check', true);
  assert.equal(nodes.get('preview-voice-play').disabled, true);
  panel.setPolicy({speak_mode: 'browser'});
  await panel.guidedReply('Current check', true);
  assert.equal(nodes.get('preview-voice-play').disabled, false);
});
