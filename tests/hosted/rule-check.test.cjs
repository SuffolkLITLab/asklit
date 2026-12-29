const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function element(tag) {
  return {
    tag, children: [],
    append(...items) {
      for (const item of items) { item.parent = this; this.children.push(item); }
    },
    prepend(...items) { this.children.unshift(...items); },
    replaceChildren(...items) { this.children = []; this.append(...items); },
    addEventListener(event, handler) { this[event] = handler; },
    setAttribute() {},
    focus() {},
    showModal() { this.open = true; },
    close() { this.open = false; },
    remove() {
      if (this.parent) this.parent.children = this.parent.children.filter(item => item !== this);
    },
    all(predicate) {
      return [...(predicate(this) ? [this] : []), ...this.children.flatMap(child => child.all(predicate))];
    },
    find(predicate) { return this.all(predicate)[0]; },
    contains(item) { return !!this.find(child => child === item); },
    querySelector(selector) {
      if (selector === 'input:checked') return this.find(child => child.checked);
    },
    querySelectorAll(selector) {
      return this.all(child => child.tag === selector || (selector === '[required]' && child.required));
    },
  };
}

const sample = {key: 'workshop', title: 'Workshop', fields: [
  {key: 'guests', label: 'Guests', question: 'How many guests?', type: 'number'},
  {key: 'day', label: 'Day', question: 'Which day?', type: 'text'},
]};
const zip = {key: 'zip', title: 'ZIP', manual_only: true, external_provider: 'Census', fields: [
  {key: 'address', label: 'Address', type: 'text', question: 'Which address?'},
  {key: 'consent', label: 'Allow sharing', type: 'boolean', question: 'Share?'},
]};
const result = {answer: 'Finished', rule: {title: 'Result', kind: 'general', groups: []}};

function setup(rules = [sample], send = () => result) {
  const window = {};
  vm.runInNewContext(fs.readFileSync('asklit/hosted/static/rule-check.js', 'utf8'), {
    window, document: {createElement: element}, URL,
  });
  const api = window.AskLitChecks;
  const root = element('div'), thread = element('div'), input = element('textarea');
  const checklist = element('button');
  input.form = {querySelector: selector => selector === 'button[name="checklist"]' ? checklist : null};
  root.dataset = {thread: 'transcript', composer: 'question'};
  root.ownerDocument = {getElementById: id => id === 'transcript' ? thread : input};
  const calls = [];
  const mount = (version, identity = 'demo:' + version) => api.mount(root, rules, version, async body => {
    calls.push(body);
    return send(body);
  }, identity);
  mount('1');
  function show(data) {
    const message = element('div');
    thread.append(message);
    api.showTool(message, data, root);
    return message;
  }
  const start = (check = {}) => show({guided_check: {key: rules[0].key, snapshot: '1', ...check}});
  const reply = (text, dictated = false) => {
    if (!dictated) input.value = text;
    return api.reply(root, input, dictated ? text : undefined);
  };
  const byText = text => thread.find(child => child.textContent === text);
  function form() {
    byText('Open as form').click();
    return thread.find(child => child.tag === 'form');
  }
  return {api, root, thread, input, checklist, show, start, reply, form, byText, calls, mount, reset: () => api.reset(root)};
}

test('manual launcher separates tools and rules and starts in the main thread', () => {
  const {root, thread, byText} = setup([sample, {...zip, tool: true}]);
  const picker = root.find(child => child.tag === 'select');
  assert.deepEqual(picker.children.map(group => [group.label, group.children[0].value]),
    [['Tools', 'zip'], ['Rules', 'workshop']]);
  root.find(child => child.textContent === 'Start in chat').click();
  assert.ok(byText('How many guests?'));
  assert.equal(thread.querySelectorAll('form').length, 0);
  assert.equal(thread.querySelectorAll('textarea').length, 0);
});

test('only current allowed tools can claim the composer, and reset releases it', () => {
  const {start, reply, input, reset, calls, byText} = setup();
  start({snapshot: 'stale'});
  start({key: 'missing'});
  assert.equal(reply('Hello'), undefined);
  assert.equal(input.value, 'Hello');
  start();
  assert.ok(byText('How many guests?'));
  reset();
  assert.equal(reply('Hello'), undefined);
  assert.equal(calls.length, 0);
});

test('the full form includes supplied answers and carries edits back into chat', async () => {
  const {start, form, reply, calls, byText, mount} = setup([sample], body =>
    body.action === 'suggest' ? {facts: {day: 'Tuesday'}, direct: true} : result);
  start({suggestions: {guests: 3}, focus: 'day'});
  const editor = form();
  const inputs = editor.querySelectorAll('input');
  assert.equal(inputs.length, 2);
  assert.equal(inputs[0].value, '3');
  inputs[0].valueAsNumber = 6;
  editor.find(child => child.textContent === 'Back to chat').click();
  assert.ok(byText('Which day?'));
  await reply('Tuesday');
  assert.deepEqual({...calls[1].facts}, {guests: 6, day: 'Tuesday'});
  assert.ok(byText('Finished'));
  assert.ok(byText('Tuesday'));
  assert.equal(reply('Another request'), undefined);
  mount('2');
  assert.ok(byText('Finished'));
  assert.ok(!byText('Open as form'));
});

test('a completed automatic tool opens a prefilled form without capturing chat', () => {
  const {show, reply, form} = setup();
  show({tool_used: 'workshop', tool_inputs: {guests: 4, day: 'Monday'}});
  assert.equal(reply('Hello'), undefined);
  assert.deepEqual(form().querySelectorAll('input').map(item => item.value), ['4', 'Monday']);
});

for (const dictated of [false, true]) {
  test('direct answers and clarification follow-ups, dictated=' + dictated, async () => {
    const {start, reply, calls, byText} = setup([sample], body => body.action === 'explain'
      ? {explanation: 'Count everyone.'} : {facts: {guests: 12}, direct: true});
    start();
    await reply('12', dictated);
    if (dictated) {
      assert.ok(byText('Guests: 12. Is that right?'));
      await reply('Who counts as a guest?');
      await reply('Children too?');
      assert.equal(calls[2].history[0].question, 'Who counts as a guest?');
      assert.ok(!JSON.stringify(calls[2]).includes('12'));
      await reply('yes');
    }
    assert.ok(byText('Which day?'));
    await reply('What date format?');
    assert.equal(calls.at(-1).focus, 'day');
    assert.equal(calls.at(-1).history.length, 0);
  });
}

test('editing an address clears permission and a failed submission needs fresh consent', async () => {
  const {start, reply, calls, form} = setup([zip], () => { throw new Error('Check the address.'); });
  start({suggestions: {address: '120 Main', consent: true}});
  const editor = form();
  const [address, yes] = editor.querySelectorAll('input');
  assert.equal(yes.checked, false);
  yes.checked = true;
  address.value = '123 Main';
  editor.input({target: address});
  assert.equal(yes.checked, false);
  yes.checked = true;
  await editor.onsubmit({preventDefault() {}});
  assert.deepEqual({...calls[0].facts}, {address: '123 Main', consent: true});
  const retry = form().querySelectorAll('input');
  assert.equal(retry[0].value, '123 Main');
  assert.equal(retry[1].checked, false);
  assert.equal(calls.length, 1);
});

test('ZIP replies use explicit permission and skip AI extraction', async () => {
  const {start, reply, calls} = setup([zip]);
  start();
  await reply('120 Main');
  await reply('yes', true);
  assert.equal(calls.length, 0);
  await reply('yes');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].action, 'run');
  start();
  await reply('123 Main');
  await reply('no');
  assert.equal(calls.length, 1);
  assert.equal(reply('yes'), undefined);
});

test('form hides dependent fields and drops their values on submission', async () => {
  const check = {...sample, fields: [
    {key: 'event', question: 'Event?', type: 'boolean', label: 'Event'},
    {...sample.fields[1], when: {event: true}},
  ]};
  const {start, form, calls} = setup([check]);
  start({suggestions: {event: true, day: 'Sunday'}});
  const editor = form();
  const [yes, no, day] = editor.querySelectorAll('input');
  assert.equal(day.parent.parent.hidden, false);
  yes.checked = false;
  no.checked = true;
  editor.change({target: no});
  assert.equal(day.parent.parent.disabled, true);
  await editor.onsubmit({preventDefault() {}});
  assert.deepEqual({...calls[0].facts}, {event: false});
});

test('directory answers and links remain visible after another check starts', async () => {
  const directory = {key: 'directory', manual_only: true, title: 'Directory', fields: [
    {key: 'town', type: 'text', label: 'Town', question: 'Which town?'},
  ]};
  const {start, reply, byText, calls} = setup([directory], () => ({
    ...result, resources: [{title: 'Local help', url: 'https://example.org/'}],
  }));
  start();
  await reply('Cambridge');
  assert.equal(calls[0].action, 'run');
  assert.equal(calls[0].facts.town, 'Cambridge');
  start();
  assert.equal(byText('Local help').href, 'https://example.org/');
  assert.ok(byText('Answers we used'));
  await reply('cancel');
  assert.equal(reply('Another question'), undefined);
});

test('a reply submitted during a pending check stays in the composer', async () => {
  let finish;
  const {start, reply, calls, input} = setup([sample], () => new Promise(resolve => { finish = resolve; }));
  start();
  const first = reply('12');
  await reply('Tuesday');
  assert.equal(input.value, 'Tuesday');
  assert.equal(calls.length, 1);
  finish({facts: {guests: 12}, direct: true});
  await first;
  assert.equal(input.value, 'Tuesday');
});

test('a requested follow-up appears in chat without clearing prior answers', async () => {
  const tool = {key: 'lookup', title: 'Lookup', manual_only: true, fields: [
    sample.fields[1], {key: 'time', label: 'Time', type: 'text', question: 'What time?', on_demand: true},
  ]};
  const {start, reply, calls, byText} = setup([tool], body =>
    body.facts.time ? result : {requires_field: 'time', follow_up: 'One more detail.'});
  start();
  await reply('Tuesday');
  assert.ok(byText('One more detail.\n\nWhat time?'));
  await reply('noon');
  assert.deepEqual({...calls[1].facts}, {day: 'Tuesday', time: 'noon'});
  assert.ok(byText('Finished'));
});

test('a topic change releases chat and resume keeps earlier answers', async () => {
  const {start, reply, calls, byText, show, api, root} = setup([sample], body => {
    if (body.action === 'explain') return {continue_chat: true};
    if (body.action === 'suggest') return {facts: {day: 'Tuesday'}, direct: true};
    return result;
  });
  start({suggestions: {guests: 3}, focus: 'day'});
  assert.equal(await reply('Where is the office?'), api.continueChat);
  assert.equal(byText('Where is the office?'), undefined);
  assert.equal(api.pausedRule(root), 'workshop');
  assert.equal(reply('Another topic'), undefined);
  show({answer: 'The office is downtown.'});
  byText('Resume rule').click();
  assert.equal(api.pausedRule(root), undefined);
  assert.ok(byText('Which day?'));
  await reply('Tuesday');
  assert.equal(calls.at(-1).facts.guests, 3);
  assert.equal(calls.at(-1).facts.day, 'Tuesday');
});

test('manual pause releases the composer until resume or reset', () => {
  const {start, reply, byText, calls, reset, api, root} = setup();
  start();
  byText('Pause rule').click();
  assert.equal(reply('Tell me about something else'), undefined);
  assert.equal(calls.length, 0);
  assert.equal(api.pausedRule(root), 'workshop');
  reset();
  assert.equal(api.pausedRule(root), undefined);
});

for (const [file, handler] of [['public-chat', 'sendMessage'], ['studio', 'submitPreview']]) {
  test(file + ' routes guided answers to the active check even with a file attached', async () => {
    const {api, root, input, start, calls} = setup([zip]);
    start();
    input.value = '120 Main St, Cambridge MA';
    const source = fs.readFileSync('asklit/hosted/static/' + file + '.js', 'utf8');
    const startIndex = source.indexOf('async function ' + handler + '(');
    const submit = vm.runInNewContext('(' + source.slice(startIndex, source.indexOf('\n};', startIndex) + 2) + ')', {
      chatVoice: {guidedReply() {}}, previewVoice: {guidedReply() {}},
      AskLitChecks: api, $: id => id.endsWith('rule-check') ? root : input,
      busy: false, metadata: {}, reflectionPending: false, previewUploadBusy: false, previewGeneration: 0, attachments: [{}], previewAttachments: [{}],
    });
    await submit({preventDefault() {}});
    assert.equal(input.value, '');
    assert.equal(calls.length, 0);
    assert.ok(root.ownerDocument.getElementById('transcript').find(item => item.textContent?.includes('Share?')));
  });
}

test('unchanged preview checks resume against the saved version after a prompt edit', async () => {
  const {start, reply, mount, byText, api, root, calls, input} = setup([sample], body =>
    body.action === 'explain' ? {continue_chat: true} :
    body.action === 'suggest' ? {facts: {day: 'Tuesday'}, direct: true} : result);
  start({suggestions: {guests: 3}, focus: 'day'});
  assert.equal(await reply('Where is the office?'), api.continueChat);
  assert.equal(input.value, 'Where is the office?');
  mount('2', 'demo:1');
  assert.equal(api.pausedRule(root), 'workshop');
  byText('Resume rule').click();
  await reply('Tuesday');
  assert.equal(calls.at(-1).snapshot, '2');
  assert.equal(calls.at(-1).facts.guests, 3);
});

test('validation errors let participants correct earlier answers in place', async () => {
  const {start, reply, thread, byText} = setup([sample], body => {
    if (body.action === 'suggest') return {facts: {day: 'Tuesday'}, direct: true};
    throw Object.assign(new Error('Enter a positive guest count.'), {status: 422});
  });
  start({suggestions: {guests: -1}, focus: 'day'});
  await reply('Tuesday');
  assert.ok(byText('Enter a positive guest count.'));
  assert.deepEqual(thread.find(child => child.tag === 'form').querySelectorAll('input').map(i => i.value),
    ['-1', 'Tuesday']);
});

test('Markdown draft controls render text and update independently of chat', () => {
  const {show, byText, thread} = setup();
  show({tool_used: 'markdown_document_v1', answer: '# Tasks\n- [ ] <img src=x>'});
  assert.ok(byText('Tasks'));
  assert.ok(byText('☐ <img src=x>'));
  assert.equal(thread.querySelectorAll('img').length, 0);
  const editor = thread.find(item => item.tag === 'textarea');
  editor.value = '# Revised';
  editor.input();
  assert.ok(byText('Revised'));
  assert.ok(!byText('Tasks'));
});

test('selected interview questions use its catalog URL and isolated history', async () => {
  const url = 'https://courtformsonline.org/ma/forms/answer';
  const rule = {key: 'court_forms_v1', title: 'Forms', manual_only: true, tool: true,
    fields: [{key:'goal', label:'Goal', type:'text', question:'Goal?'}]};
  const {start, reply, byText, calls, thread} = setup([rule], data => data.action === 'run'
    ? {...result, resources: [{title: 'Answer', url}]} : {explanation: 'Gather the papers.', preparation: 'Bring records.'});
  start();
  await reply('eviction');
  const panel = byText('Review this form and ask questions').parent;
  panel.open = true;
  panel.toggle();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls[1].form_url, url);
  assert.equal(calls[1].action, 'form_details');
  assert.ok(byText('Bring records.'));
  await byText('Ask AI if this form fits').click();
  assert.equal(calls[2].action, 'explain');
  panel.querySelectorAll('input')[0].value = 'What papers?';
  byText('Ask').click();
  assert.equal(calls[3].history[0].explanation, 'Gather the papers.');
  assert.equal(thread.find(item => item.tag === 'a').href, url);
});

test('checklist action requires the document tool and yields to an active check', async () => {
  assert.equal(setup().checklist.hidden, true);
  const draft = {key: 'markdown_document_v1', title: 'Draft', tool: true, fields: []};
  const {start, reply, checklist, api, root} = setup([sample, draft]);
  assert.equal(checklist.hidden, false);
  start();
  assert.equal(checklist.hidden, true);
  await reply('cancel');
  assert.equal(checklist.hidden, false);
  api.mount(root, [], '2', () => {}, 'no-tools');
  assert.equal(checklist.hidden, true);
});

test('manual text stays literal and checklist sharing waits for a separate send', async () => {
  const rule = {key:'court_finder_v1', title:'Court', tool:true, manual_only:true, fields:[sample.fields[1]]};
  const draft = {key:'markdown_document_v1', title:'Draft', tool:true, fields:[]};
  const {start, reply, calls, byText, input} = setup([rule, draft]);
  start();
  await reply('What is this?');
  assert.equal(calls[0].action, 'run');
  assert.equal(calls[0].facts.day, 'What is this?');
  assert.equal(input.value, '');
  byText('Add to message').click();
  assert.match(input.value, /Make a checklist for me using this result:\s+Finished/);
  assert.ok(!input.value.includes('What is this?'));
  assert.equal(calls.length, 1);
});

test('numbered Markdown steps keep their original numbers across blank lines', () => {
  const {show, byText} = setup();
  show({tool_used:'markdown_document_v1',answer:'# Tasks\n1. Gather\n\n2. File'});
  assert.equal(byText('Gather').value, 1);
  assert.equal(byText('File').value, 2);
});

test('automatic CFO results allow review and questions without confirmation or automatic launch', async () => {
  const url = 'https://courtformsonline.org/ma/forms/answer';
  const rule = {key: 'court_forms_v1', title: 'Forms', manual_only: true, tool: true,
    fields: [{key:'goal', label:'Goal', type:'text', question:'Goal?'}]};
  const {show, byText, calls, thread, reply} = setup([rule], data => data.action === 'form_details'
    ? {preparation:'Gather your papers.'} : {explanation:'This makes an answer.'});
  show({tool_used:rule.key, tool_inputs:{goal:'eviction'}, tool_links:[{title:'Answer', url}]});
  assert.equal(calls.length, 0);
  assert.equal(reply('Next question'), undefined);
  assert.equal(thread.querySelectorAll('a').length, 1);
  assert.equal(byText('Open on Court Forms Online').href, url);
  const panel = byText('Review this form and ask questions').parent;
  panel.open = true;
  await panel.toggle();
  assert.ok(byText('Gather your papers.'));
  panel.querySelectorAll('input')[0].value = 'What does it make?';
  await byText('Ask').click();
  assert.ok(byText('This makes an answer.'));
  assert.deepEqual(calls.map(c => c.action), ['form_details','explain']);
  assert.ok(calls.every(c => c.form_url === url && c.snapshot === '1'));
});
