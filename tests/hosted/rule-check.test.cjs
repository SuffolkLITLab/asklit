const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function element(tag) {
  return {
    tag, children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    addEventListener(event, handler) { this[event] = handler; },
    setAttribute() {},
    focus() {},
    find(predicate) {
      if (predicate(this)) return this;
      for (const child of this.children) {
        const match = child.find(predicate);
        if (match) return match;
      }
    },
    contains(item) { return !!this.find(child => child === item); },
  };
}

for (const matched of [true, false]) {
  test(`directory check retains review and restart controls (matched=${matched})`, async () => {
    const window = {};
    vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
      window, document: { createElement: element }, URL, requestAnimationFrame: fn => fn(),
    });
    const root = element('div');
    const byText = text => root.find(child => child.textContent === text);
    const submit = () => root.find(child => child.tag === 'form').onsubmit({preventDefault() {}});
    const check = {
      title: 'Directory', key: 'resource_directory_v1', manual_only: true,
      fields: [{ key: 'town', type: 'text', label: 'Town', question: 'Which town?' }],
    };
    window.AskLitChecks.mount(root, [check], '1', async () => ({
      answer: matched ? 'Match' : 'No match',
      resources: matched ? [{title: 'Local help', url: 'https://example.org/'}] : [],
      rule: { title: check.title, kind: 'calculated', groups: [] },
    }), 'demo');
    await submit();
    root.find(child => child.tag === 'input').value = 'Cambridge';
    await submit();
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(byText(matched ? 'Match' : 'No match'));
    if (matched) assert.equal(byText('Local help').href, 'https://example.org/');
    assert.ok(byText('Answers we used'));
    assert.ok(byText('Change an answer'));
    byText('Start over').click();
    assert.ok(byText('Use question cards'));
  });
}

test('the participant picker separates tools from authored rules', () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: { createElement: element },
  });
  const root = element('div');
  window.AskLitChecks.mount(root, [
    {key: 'workshop', title: 'Will my group fit?', fields: []},
    {key: 'calendar', title: 'Add calendar days', fields: [], tool: true},
  ], '1', () => {}, 'demo');
  const picker = root.find(child => child.tag === 'select');
  assert.deepEqual(picker.children.map(group => [group.label, group.children[0].value]),
    [['Tools', 'calendar'], ['Rules', 'workshop']]);
  assert.equal(picker.value, 'calendar');
});

test('chat opens only a matching saved check and never submits it automatically', () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: { createElement: element },
  });
  const root = element('div');
  root.dataset = { label: 'Tools and rules · Test manually' };
  const checks = [
    {key: 'calendar', title: 'Calendar', tool: true, fields: []},
    {key: 'workshop', title: 'Workshop', fields: [
      {key: 'guests', label: 'Guests', question: 'How many guests?', type: 'number'},
    ]},
  ];
  window.AskLitChecks.mount(root, checks, '7', () => assert.fail('unexpected submission'), 'demo');
  const details = root.children[0];
  details.scrollIntoView = () => {};
  assert.equal(details.children[0].textContent, root.dataset.label);
  function open(key, snapshot) {
    window.AskLitChecks.showTool(element('div'), {guided_check: {key, snapshot}}, root);
  }
  open('workshop', '6');
  open('other', '7');
  assert.ok(!details.open);
  open('workshop', '7');
  assert.equal(details.open, true);
  assert.ok(root.find(child => child.textContent === 'How many guests?'));
});

test('the optional answer is visible and stays editable when switching to conversation', () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: { createElement: element },
  });
  const root = element('div');
  const checks = [
    {key: 'workshop', title: 'Workshop', fields: [
      {key: 'guests', label: 'Guests', question: 'How many guests?', type: 'number'},
    ]},
    {key: 'directory', title: 'Directory', manual_only: true, fields: []},
  ];
  window.AskLitChecks.mount(root, checks, '1', () => assert.fail('unexpected submission'), 'demo');
  const form = root.find(child => child.tag === 'form');
  assert.equal(form.find(child => child.tag === 'details'), undefined);
  const note = form.find(child => child.tag === 'textarea');
  const wrapper = form.children.find(child => child.contains(note));
  const select = form.find(child => child.tag === 'select');
  select.value = 'directory';
  select.change();
  assert.equal(wrapper.hidden, true);
  select.value = 'workshop';
  select.change();
  assert.equal(wrapper.hidden, false);
  note.value = 'Twelve guests';
  form.find(child => child.textContent === 'Talk through it').click();
  assert.equal(root.find(child => child.tag === 'textarea').value, 'Twelve guests');
});
