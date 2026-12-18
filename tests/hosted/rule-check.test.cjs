const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function element(tag) {
  return {
    tag, children: [],
    append(...items) { this.children.push(...items); },
    prepend(...items) { this.children.unshift(...items); },
    replaceChildren(...items) { this.children = items; },
    addEventListener(event, handler) { this[event] = handler; },
    setAttribute() {},
    focus() {},
    remove() {},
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
  const message = element('div');
  function open(key, snapshot) {
    window.AskLitChecks.showTool(message, {guided_check: {key, snapshot}}, root);
  }
  open('workshop', '6');
  open('other', '7');
  assert.ok(!details.open);
  open('workshop', '7');
  assert.ok(!details.open);
  assert.ok(message.find(child => child.textContent === 'How many guests?'));
  assert.ok(!root.find(child => child.textContent === 'How many guests?'));
  window.AskLitChecks.reset(root);
  assert.ok(!message.find(child => child.tag === 'input'));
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

test('partial tool requests open on the missing question and allow editing earlier answers', () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element},
  });
  const root = element('div');
  const check = {key: 'example', title: 'Example', fields: [
    {key: 'start', label: 'Start', question: 'Start date?', type: 'text'},
    {key: 'days', label: 'Days', question: 'How many days?', type: 'number'},
  ]};
  window.AskLitChecks.mount(root, [check], '1', () => assert.fail('unexpected submission'), 'demo');
  root.children[0].scrollIntoView = () => {};
  const first = element('div');
  const second = element('div');
  window.AskLitChecks.showTool(first, {guided_check: {
    key: check.key, snapshot: '1', focus: 'days', suggestions: {start: '2026-01-01'},
  }}, root);
  assert.ok(first.find(child => child.textContent === 'How many days?'));
  first.find(child => child.textContent === 'Back').click();
  assert.equal(first.find(child => child.tag === 'input').value, '2026-01-01');
  window.AskLitChecks.showTool(second, {tool_picker: '1'}, root);
  assert.ok(second.find(child => child.textContent === 'Use question cards'));
  assert.equal(first.find(child => child.tag === 'input').value, '2026-01-01');
});

test('typed replies use a neutral confirmation and the default guideline year can be changed', async () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element},
  });
  const root = element('div');
  const check = {key: 'federal_poverty_guideline', title: 'Guideline', fields: [
    {key: 'year', label: 'Guideline year', type: 'number', question: 'Which year?', default: 2031},
    {key: 'zone', label: 'State', type: 'text', question: 'Which state?'},
  ]};
  const byText = text => root.find(child => child.textContent === text);
  window.AskLitChecks.mount(root, [check], '1', async body => {
    assert.equal(body.focus, 'zone');
    return {facts: {zone: 'Hawaii'}};
  }, 'demo');
  byText('Talk through it').click();
  assert.ok(byText('Guideline year: 2031.'));
  assert.ok(byText('Which state?'));
  assert.ok(!byText('Which year?'));
  root.find(child => child.tag === 'textarea').value = 'Hawaii';
  await root.find(child => child.tag === 'form').onsubmit({preventDefault() {}});
  assert.ok(byText('State: Hawaii. Is that right? If yes, I’ll run the check.'));
  byText('Change guideline year').click();
  assert.ok(byText('Which year?'));
});

for (const dictated of [false, true]) {
  test(`direct answers advance immediately only when typed (dictated=${dictated})`, async () => {
    let voice;
    const window = {
      AskLitRuleVoice: { mount(host, options) { voice = options; return {stop() {}, destroy() {}}; } },
    };
    vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
      window, document: {createElement: element},
    });
    const root = element('div');
    const check = {key: 'example', title: 'Example', fields: [
      {key: 'zone', label: 'State', type: 'text', question: 'Which state?'},
      {key: 'size', label: 'Household size', type: 'number', question: 'How many people?'},
    ]};
    const byText = text => root.find(child => child.textContent === text);
    window.AskLitChecks.mount(root, [check], '1', async body => {
      assert.equal(body.action, 'suggest');
      assert.equal(body.focus, 'zone');
      return {facts: {zone: 'MA'}, direct: true};
    }, 'demo', {});
    byText('Talk through it').click();
    if (dictated) voice.setText('MA');
    else root.find(child => child.tag === 'textarea').value = 'MA';
    await root.find(child => child.tag === 'form').onsubmit({preventDefault() {}});
    assert.equal(!!byText('How many people?'), !dictated);
    assert.equal(!!byText('State: MA. Is that right?'), dictated);
  });
}

test('a failed ZIP submission returns to the editable address and clears permission', async () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element},
  });
  const root = element('div');
  const check = {key: 'zip', title: 'ZIP', manual_only: true, external_provider: 'Census', fields: [
    {key: 'address', label: 'Address', type: 'text', question: 'Which address?'},
    {key: 'consent', label: 'Allow sharing', type: 'boolean', question: 'Share?'},
  ]};
  const message = element('div');
  const form = () => message.find(child => child.tag === 'form');
  const submit = () => form().onsubmit({preventDefault() {}});
  window.AskLitChecks.mount(root, [check], '1', async () => { throw new Error('Check the city.'); }, 'demo');
  root.children[0].scrollIntoView = () => {};
  window.AskLitChecks.showTool(message, {guided_check: {
    key: 'zip', snapshot: '1', focus: 'consent', suggestions: {address: '120 Main'},
  }}, root);
  message.find(child => child.tag === 'fieldset').querySelector = () => ({value: 'true'});
  submit();
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(message.find(child => child.textContent === 'Check the city.'));
  assert.equal(message.find(child => child.tag === 'input').value, '120 Main');
  submit();
  assert.equal(message.find(child => child.type === 'radio').checked, false);
});

test('Preview keeps completed results when a new draft retires older forms', async () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element}, requestAnimationFrame: fn => fn(),
  });
  const root = element('div');
  root.dataset = {thread: 'transcript'};
  const check = {key: 'directory', title: 'Directory', fields: [
    {key: 'town', label: 'Town', question: 'Which town?', type: 'text'},
  ]};
  const send = async () => ({answer: 'Match', rule: {title: 'Directory', groups: []}});
  window.AskLitChecks.mount(root, [check], '1', send, 'demo:1');
  function open() {
    const message = element('div');
    window.AskLitChecks.showTool(message, {guided_check: {
      key: check.key, snapshot: '1', clarification: 'Which Springfield?',
    }}, root);
    const host = message.children[0];
    host.querySelector = () => host.find(child => child.className === 'rule-check-answer');
    host.querySelectorAll = () => [];
    return host;
  }
  const first = open();
  assert.ok(first.find(child => child.textContent === 'Which Springfield?'));
  first.find(child => child.tag === 'input').value = 'Springfield, MA';
  await first.find(child => child.tag === 'form').onsubmit({preventDefault() {}});
  await new Promise(resolve => setImmediate(resolve));
  const second = open();
  window.AskLitChecks.mount(root, [check], '2', send, 'demo:2');
  assert.ok(first.find(child => child.textContent === 'Match'));
  assert.ok(!second.find(child => child.tag === 'input'));
  assert.match(second.children[0].textContent, /restart/);
});

test('questions in conversation keep the pending answer and carry only field discussion', async () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element},
  });
  const root = element('div');
  const calls = [];
  const check = {key: 'example', title: 'Example', fields: [
    {key: 'size', label: 'Group size', type: 'number', question: 'How many people?'},
    {key: 'day', label: 'Day', type: 'text', question: 'Which day?'},
  ]};
  window.AskLitChecks.mount(root, [check], '1', async body => {
    calls.push(body);
    if (body.action === 'suggest') return {facts: {size: 12}};
    return {explanation: 'Count everyone attending.'};
  }, 'demo');
  const byText = text => root.find(child => child.textContent === text);
  const submit = text => {
    root.find(child => child.tag === 'textarea').value = text;
    return root.find(child => child.tag === 'form').onsubmit({preventDefault() {}});
  };
  byText('Talk through it').click();
  await submit('I have 12 guests');
  await submit('Who counts as a guest?');
  await submit('Children too?');
  assert.deepEqual(calls.map(c => c.action), ['suggest', 'explain', 'explain']);
  assert.equal(calls[2].history[0].question, 'Who counts as a guest?');
  assert.ok(!JSON.stringify(calls[2]).includes('12'));
  assert.equal(byText('Yes, that’s right').hidden, false);
  await submit('Yes');
  assert.ok(byText('Which day?'));
  await submit('What date format?');
  assert.equal(calls[3].focus, 'day');
  assert.equal(calls[3].history.length, 0);
});
