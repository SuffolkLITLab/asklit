const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setupExamples(initialPrompt = 'You are a helpful assistant.', confirmResult = true) {
  const nodes = new Map();
  const makeNode = (id) => ({
    id,
    value: '',
    checked: false,
    hidden: true,
    children: [],
    closed: false,
    modalShown: false,
    focused: false,
    replaceChildren() { this.children = []; },
    append(...items) { this.children.push(...items); },
    close() { this.closed = true; this.modalShown = false; },
    showModal() { this.modalShown = true; this.closed = false; },
    focus() { this.focused = true; },
  });
  const $ = (id) => {
    if (!nodes.has(id)) nodes.set(id, makeNode(id));
    return nodes.get(id);
  };
  $('prompt').value = initialPrompt;
  const tools = [{value: 'court_forms_v1', checked: false}];
  $('approved-tool-choices').querySelectorAll = () => tools;
  const voice = {voice_enabled: true, voice_mode: 'browser'};
  let readProfileCalls = 0;
  let previewIntroCalls = 0;
  let dirtyCalls = 0;
  let confirmCalls = 0;
  const notices = [];
  const context = {
    readAuthorVoice: () => voice,
    updateToolSummary() {},
    syncFeatureTab: name => { $(name + '-tab').hidden = !$(name + '-enabled').checked; },
    $,
    el: (tag, text, cls) => ({
      tag,
      textContent: text,
      className: cls,
      children: [],
      append(...items) { this.children.push(...items); },
    }),
    confirm: () => { confirmCalls++; return confirmResult; },
    readProfile: () => { readProfileCalls++; },
    renderPreviewIntro: () => { previewIntroCalls++; },
    markDirty: () => { dirtyCalls++; },
    notice: (msg) => { notices.push(msg); },
  };
  const source = fs.readFileSync('asklit/hosted/static/studio.js', 'utf8');
  const slice = source.slice(
    source.indexOf('const PROMPT_EXAMPLES ='),
    source.indexOf('$("prompt-examples").onclick')
  );
  vm.createContext(context);
  vm.runInContext(slice + '\nthis.__PROMPT_EXAMPLES = PROMPT_EXAMPLES;', context);
  return {
    $,
    tools, voice, examples: context.__PROMPT_EXAMPLES,
    applyPromptExample: context.applyPromptExample,
    openPromptExamples: context.openPromptExamples,
    stats: () => ({ readProfileCalls, previewIntroCalls, dirtyCalls, confirmCalls, notices }),
  };
}

test('defines all 6 expected starter examples with only memo-feedback enabling uploads', () => {
  const ui = setupExamples();
  assert.deepEqual(
    Array.from(ui.examples.map((e) => e.id)),
    ['client-intake', 'clinic-reflection', 'memo-feedback', 'ma-court-forms', 'form-faq', 'appointment-prep']
  );
  for (const example of ui.examples) {
    assert.ok(example.title.length > 0);
    assert.ok(example.summary.length > 0);
    assert.ok(example.prompt.length > 0);
    assert.ok(example.welcome.length > 0);
    assert.ok(example.starters.length >= 3);
  }
  const memo = ui.examples.find((e) => e.id === 'memo-feedback');
  assert.equal(memo.uploads_enabled, true);
  assert.ok(memo.upload_prompt && memo.upload_prompt.length > 20);
  for (const other of ui.examples.filter((e) => e.id !== 'memo-feedback')) {
    assert.ok(!other.uploads_enabled);
  }
});

test('applying memo-feedback onto default prompt enables uploads and fills upload prompt without confirm', () => {
  const ui = setupExamples('You are a helpful assistant.');
  ui.openPromptExamples();
  assert.equal(ui.$('prompt-examples-dialog').modalShown, true);
  assert.equal(ui.$('prompt-examples-list').children.length, 6);

  const memo = ui.examples.find((e) => e.id === 'memo-feedback');
  const applied = ui.applyPromptExample(memo);
  assert.equal(applied, true);
  assert.equal(ui.stats().confirmCalls, 0);
  assert.equal(ui.$('prompt').value, memo.prompt);
  assert.equal(ui.$('welcome').value, memo.welcome);
  assert.equal(ui.$('starters').value, memo.starters.join('\n'));
  assert.equal(ui.$('uploads-enabled').checked, true);
  assert.equal(ui.$('upload-prompt-group').hidden, false);
  assert.equal(ui.$('upload-prompt').value, memo.upload_prompt);
  assert.equal(ui.$('prompt-examples-dialog').closed, true);
  assert.equal(ui.$('prompt').focused, true);
  assert.equal(ui.stats().readProfileCalls, 1);
  assert.equal(ui.stats().previewIntroCalls, 1);
  assert.equal(ui.stats().dirtyCalls, 1);
});

test('applying client-intake does not turn on uploads', () => {
  const ui = setupExamples('');
  const intake = ui.examples.find((e) => e.id === 'client-intake');
  assert.equal(ui.applyPromptExample(intake), true);
  assert.equal(ui.$('uploads-enabled').checked, false);
  assert.equal(ui.$('upload-prompt').value, '');
});

test('custom prompt triggers confirmation and respects cancellation', () => {
  const ui = setupExamples('My custom clinic instructions.', false);
  const faq = ui.examples.find((e) => e.id === 'form-faq');
  const applied = ui.applyPromptExample(faq);
  assert.equal(applied, false);
  assert.equal(ui.stats().confirmCalls, 1);
  assert.equal(ui.$('prompt').value, 'My custom clinic instructions.');
  assert.equal(ui.stats().dirtyCalls, 0);
});

test('custom starters or welcome also trigger confirmation and cards use phrasing spans inside button', () => {
  const ui = setupExamples('You are a helpful assistant.', false);
  ui.$('welcome').value = 'Custom welcome greeting';
  const faq = ui.examples.find((e) => e.id === 'form-faq');
  assert.equal(ui.applyPromptExample(faq), false);
  assert.equal(ui.stats().confirmCalls, 1);
  assert.equal(ui.$('welcome').value, 'Custom welcome greeting');

  ui.openPromptExamples();
  const firstCard = ui.$('prompt-examples-list').children[0];
  assert.equal(firstCard.tag, 'button');
  assert.ok(firstCard.children.every((child) => child.tag === 'span'));
});

test('appointment prep keeps the timezone token in the author prompt only', () => {
  const ui = setupExamples('');
  const example = ui.examples.find((e) => e.id === 'appointment-prep');
  assert.equal(ui.applyPromptExample(example), true);
  assert.match(ui.$('prompt').value, /\{\{today:America\/New_York\}\}/);
  assert.doesNotMatch(ui.$('welcome').value + ui.$('starters').value, /\{\{today/);
  assert.equal(ui.$('uploads-enabled').checked, false);
});

test('Massachusetts example enables the CFO lookup without dropping existing selections', () => {
  const ui = setupExamples();
  ui.tools.push({value: 'court_finder_v1', checked: true});
  const example = ui.examples.find(e => e.id === 'ma-court-forms');
  assert.equal(ui.applyPromptExample(example), true);
  assert.equal(ui.$('tools-enabled').checked, true);
  assert.equal(ui.$('tools-tab').hidden, false);
  assert.ok(ui.tools.every(t => t.checked));
  assert.match(ui.$('prompt').value, /court_forms_v1/);
  assert.match(ui.$('starters').value, /eviction defense/);
  assert.match(ui.$('welcome').value, /Massachusetts/);
  assert.equal(ui.$('uploads-enabled').checked, false);
  assert.equal(ui.stats().dirtyCalls, 1);
});

test('CFO example respects restrictions, tool capacity, voice settings and cancellation', () => {
  for (const reason of ['unavailable', 'full', 'voice', 'cancel']) {
    const ui = setupExamples('Keep this', reason !== 'cancel');
    if (reason === 'unavailable') ui.tools.length = 0;
    if (reason === 'full') for (let i = 0; i < 8; i++) ui.tools.push({value: String(i), checked: true});
    if (reason === 'voice') ui.voice.voice_mode = 'voice-to-voice';
    ui.openPromptExamples();
    const index = ui.examples.findIndex(e => e.id === 'ma-court-forms');
    assert.equal(ui.$('prompt-examples-list').children[index].disabled, reason !== 'cancel');
    assert.equal(ui.applyPromptExample(ui.examples[index]), false);
    assert.equal(ui.$('tools-enabled').checked, false);
    assert.equal(ui.$('prompt').value, 'Keep this');
    assert.equal(ui.stats().dirtyCalls, 0);
  }
});
