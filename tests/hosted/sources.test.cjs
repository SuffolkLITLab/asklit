const { test } = require('node:test');
const assert = require('node:assert/strict');
const sources = require('../../asklit/hosted/static/sources.js');
const doc = { createElement(tag) {
  return { tag, children: [], attributes: {},
    append(...items) { this.children.push(...items); },
    setAttribute(name, value) { this.attributes[name] = value; },
  };
} };

test('source references use titles and safely link to the original resource', () => {
  const source = { filename: 'guide.pdf', title: 'Tenant rights <guide>',
    url: 'https://example.org/guide', page: 2, content: '<untrusted excerpt>' };
  const rendered = sources.details(source, doc);
  assert.equal(rendered.children[0].textContent, 'Tenant rights <guide>, page 2');
  assert.equal(rendered.children[1].textContent, '<untrusted excerpt>');
  const link = rendered.children[2];
  assert.equal(link.href, source.url);
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noopener noreferrer');
  assert.match(link.attributes['aria-label'], /Tenant rights/);
});

test('legacy references fall back to filenames and unsafe links are never rendered', () => {
  for (const url of ['', undefined, 'javascript:alert(1)', 'data:text/html,bad', '/relative']) {
    const rendered = sources.details({ filename: 'guide.pdf', page: 1, content: 'Text', url }, doc);
    assert.equal(rendered.children[0].textContent, 'guide.pdf, page 1');
    assert.equal(rendered.children.length, 2);
  }
});
