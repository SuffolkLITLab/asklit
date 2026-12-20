const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const window = {};
vm.runInNewContext(fs.readFileSync('asklit/hosted/static/open311.js', 'utf8'), {window, URL, Blob});
const convert = services => window.AskLitOpen311(JSON.stringify(services), 'City', 'https://example.org/311',
  ['town','intent','title','url','phone','description','updated']);

test('Open311 service list becomes reviewable CSV with local IDs and escaped names', () => {
  const csv = convert([{service_name: 'Park, "cleanup"', service_code: '001', description: 'City\nservice'}]);
  assert.equal(csv, 'town,intent,title,url,phone,description,updated,service_code\n' +
    '"City","Park, ""cleanup""","Park, ""cleanup""","https://example.org/311","","City service","","001"\n');
});

test('malformed service lists and spreadsheet formulas fail before download', () => {
  for (const items of [[], {}, [null], [{service_name: 'Health'}],
    [{service_name: ' ＝2', service_code: '01'}], [{service_name:'Pickup',service_code:'@cmd'}]])
    assert.throws(() => convert(items));
});
