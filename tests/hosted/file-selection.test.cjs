const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// Exercise Studio's selection handlers with a small DOM, without loading auth or voice.
function editor(profile, docs) {
  const nodes = new Map();
  function element(tag, text) {
    return {
      tag, textContent: text, children: [], value: '', checked: false,
      handlers: {},
      append(...children) { this.children.push(...children); },
      replaceChildren() { this.children = []; },
      addEventListener(event, handler) { this.handlers[event] = handler; },
      querySelectorAll() {
        return this.children.flatMap(label => label.children || [])
          .filter(input => input.tag === 'input' && input.checked);
      },
    };
  }
  const $ = id => {
    if (!nodes.has(id)) nodes.set(id, element('div'));
    return nodes.get(id);
  };
  $('profile-key').value = profile.key;
  $('profile-kb').value = profile.knowledgebase;
  const state = {
    $, el: element, bot: { config: { profiles: [profile] } },
    profileIndex: 0, draftDocuments: docs,
    lines: text => text.split('\n').filter(Boolean), markDirty() {}, renderTopicLink() {},
  };
  const source = fs.readFileSync('asklit/hosted/static/studio.js', 'utf8');
  vm.createContext(state);
  vm.runInContext(source.slice(source.indexOf('function readProfile()'),
    source.indexOf('const authorVoicePanel')), state);
  vm.runInContext(source.slice(source.indexOf("function sourceDetails("),
    source.indexOf("function sourceEditor(")), state);
  state.renderConnectedFiles();
  const checkbox = name => $('connected-files').children
    .flatMap(label => label.children || []).find(input => input.value === name);
  function toggle(input, checked) {
    input.checked = checked;
    input.handlers.change();
  }
  return { state, $, checkbox, toggle };
}

const docs = ['one.txt', 'two.txt'].map(filename => ({
  filename, status: 'ready', knowledgebase: 'default',
}));
const profile = files => ({ key: 'default', knowledgebase: 'default', connected_files: files });

test('unchecking files persists through refresh, including unchecking every file', () => {
  const p = profile([]);
  const ui = editor(p, docs);
  assert.equal(ui.$('all-files').checked, true);
  ui.toggle(ui.checkbox('two.txt'), false);
  assert.deepEqual(Array.from(p.connected_files), ['one.txt']);
  ui.state.renderConnectedFiles();
  assert.equal(ui.checkbox('two.txt').checked, false);
  ui.toggle(ui.checkbox('one.txt'), false);
  assert.equal(p.files_enabled, false);
  ui.state.renderConnectedFiles();
  assert.equal(ui.$('knowledge-hint').textContent, 'No documents connected');
  ui.toggle(ui.$('all-files'), true);
  ui.state.readProfile();
  assert.equal(p.files_enabled, true);
  assert.equal(p.connected_files.length, 0);
  assert.equal(ui.checkbox('two.txt').checked, true);
});

test('missing filenames remain visible and can be excluded without typing', () => {
  const p = profile(['gone.txt', 'one.txt']);
  const ui = editor(p, docs);
  assert.equal(ui.checkbox('gone.txt').checked, true);
  ui.toggle(ui.checkbox('gone.txt'), false);
  assert.deepEqual(Array.from(p.connected_files), ['one.txt']);
  ui.state.renderConnectedFiles();
  assert.equal(ui.checkbox('gone.txt'), undefined);
  assert.equal(ui.$('knowledge-hint').textContent, '1 document connected');
});
