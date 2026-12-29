const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('preview shows current user-facing copy and editable starter buttons', () => {
  const nodes = new Map();
  const $ = id => {
    if (!nodes.has(id)) nodes.set(id, {
      value: '', children: [], hidden: false,
      replaceChildren() { this.children = []; },
      append(node) { this.children.push(node); },
      querySelectorAll() { return this.children; },
      focus() { this.focused = true; },
    });
    return nodes.get(id);
  };
  const context = {
    $, el: (tag, text, cls) => ({ tag, textContent: text, className: cls }),
    AskLitSources: { renderInstructions(container, value) { container.textContent = value; } },
    lines: text => text.split('\n').map(line => line.trim()).filter(Boolean),
  };
  const source = fs.readFileSync('asklit/hosted/static/studio.js', 'utf8');
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('function renderPreviewIntro()'),
    source.indexOf('function appendMessage(')), context);
  $('welcome').value = 'Welcome! How can I help?';
  $('student-instructions').value = 'Read the case before starting.';
  $('topic-participant-instructions').value = 'Read the weekly handout.';
  $('starters').value = 'Help me understand my options.\n\nWhat should I do first?';
  const reference = { hidden: false };
  $('transcript').children.push(reference);
  $('show-citations').checked = false;
  context.renderPreviewIntro();
  assert.equal(reference.hidden, true);
  assert.equal($('preview-opening').textContent, $('welcome').value);
  assert.equal($('preview-instructions-text').textContent, $('student-instructions').value + '\n\nRead the weekly handout.');
  assert.equal($('preview-instructions').hidden, false);
  assert.equal($('preview-starters').children.length, 2);
  const button = $('preview-starters').children[0];
  assert.equal(button.type, 'button');
  button.onclick();
  assert.equal($('question').value, 'Help me understand my options.');
  assert.equal($('question').focused, true);
  // Switching profiles or returning after edits replaces the previous intro.
  $('show-citations').checked = true;
  $('starters').value = 'A different topic';
  $('welcome').value = '';
  $('student-instructions').value = '';
  $('topic-participant-instructions').value = '';
  context.renderPreviewIntro();
  assert.equal(reference.hidden, false);
  assert.equal($('preview-opening').hidden, true);
  assert.equal($('preview-instructions').hidden, true);
  assert.equal($('preview-starters').children.length, 1);
  assert.equal($('preview-starters').children[0].textContent, 'A different topic');
});

test('a slow save preserves newer rule edits and advances the version for the next save', async () => {
  const source = fs.readFileSync('asklit/hosted/static/studio.js', 'utf8');
  const context = {
    bot: {id: 'demo', version: 3, config: {rules: []}}, editGeneration: 0,
    $: () => ({}), document: {querySelectorAll: () => []}, readConfig() {},
    api: async () => ({id: 'demo', version: 4, config: {rules: []}}),
  };
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('async function save()'),
    source.indexOf('async function dashboard()')), context);
  const saving = context.save();
  context.bot.config.rules.push({key: 'new_rule'});
  context.editGeneration++;
  await assert.rejects(saving, /Save again/);
  assert.equal(context.bot.version, 4);
  assert.equal(context.bot.config.rules[0].key, 'new_rule');
});
