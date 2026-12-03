const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function loadRenderFooter() {
  const source = fs.readFileSync('asklit/hosted/static/public-chat.js', 'utf8');
  const context = {
    document: {
      createElement: (tag) => ({ tag }),
      createTextNode: (text) => ({ nodeType: 3, textContent: text }),
    },
  };
  vm.createContext(context);
  vm.runInContext(
    source.slice(
      source.indexOf('const ASKLIT_OVERVIEW_URL'),
      source.indexOf('function showMetadata(')
    ),
    context
  );
  return context.renderFooter;
}

function makeContainer() {
  return {
    children: [],
    textContent: '',
    replaceChildren(...nodes) {
      this.children = nodes;
      this.textContent = nodes.map((n) => n.textContent).join('');
    },
  };
}

test('renderFooter links "Made with AskLit" to the AskLit overview page', () => {
  const renderFooter = loadRenderFooter();
  const container = makeContainer();
  renderFooter(container, 'Made with AskLit');
  assert.equal(container.textContent, 'Made with AskLit');
  const link = container.children.find((n) => n.tag === 'a');
  assert.ok(link);
  assert.equal(link.href, 'https://assemblyline.suffolklitlab.org/docs/asklits/overview/');
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noopener noreferrer');
  assert.equal(link.textContent, 'Made with AskLit');
});

test('renderFooter preserves surrounding prefix and suffix text around the link', () => {
  const renderFooter = loadRenderFooter();
  const container = makeContainer();
  renderFooter(container, 'Housing Clinic · Made with AskLit!');
  assert.equal(container.children.length, 3);
  assert.equal(container.children[0].textContent, 'Housing Clinic · ');
  assert.equal(container.children[1].tag, 'a');
  assert.equal(container.children[1].textContent, 'Made with AskLit');
  assert.equal(container.children[2].textContent, '!');
});

test('renderFooter renders custom footer text without creating a link', () => {
  const renderFooter = loadRenderFooter();
  const container = makeContainer();
  renderFooter(container, 'Suffolk Law Clinic');
  assert.equal(container.textContent, 'Suffolk Law Clinic');
  assert.equal(container.children.length, 0);
});
