const test = require('node:test');
const assert = require('node:assert/strict');

global.window = global;
require('../frontend/security.js');
const security = global.JansevaSecurity;

const requiredHeader = 'complaint_id,district,department,category,status,text';

test('HTML rendering escapes untrusted markup and quotes', () => {
  assert.equal(security.escapeHTML(`<img src=x onerror="alert(1)">`), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
});

test('CSV parsing handles quoted commas, embedded lines, and doubled quotes', () => {
  assert.deepEqual(security.parseCSV('a,b\n"one,two","line 1\nline 2 and ""quote"""'), [
    ['a', 'b'],
    ['one,two', 'line 1\nline 2 and "quote"']
  ]);
});

test('CSV parsing rejects unclosed and misplaced quotes', () => {
  assert.throws(() => security.parseCSV('a,b\n"unfinished,x'), /unclosed/);
  assert.throws(() => security.parseCSV('a,b\none"two,three'), /unquoted/);
});

test('CSV import requires unique, supported headers and valid fields', () => {
  assert.throws(() => security.parseComplaintCSV('a,b\n1,2'), /Missing required columns/);
  assert.throws(() => security.parseComplaintCSV(`${requiredHeader},text\n1,Bhopal,Water Supply,Leakage,Pending,ok,again`), /unique/);
  assert.throws(() => security.parseComplaintCSV(`${requiredHeader}\nID,Bhopal,Water Supply,Leakage,Unknown,ok`), /Status must be/);
  assert.throws(() => security.parseComplaintCSV(`${requiredHeader},priority\nID,Bhopal,Water Supply,Leakage,Pending,ok,Super`), /Priority must be/);
  assert.throws(() => security.parseComplaintCSV(`${requiredHeader},created_at\nID,Bhopal,Water Supply,Leakage,Pending,ok,2026-02-31`), /valid YYYY-MM-DD/);
});

test('CSV import preserves bilingual content, redacts contacts, and skips known IDs', () => {
  const input = `${requiredHeader},created_at,repeat,area,priority\nID-1,Bhopal,Water Supply,Leakage,Pending,"Email hi@example.test or call 555 123 4567",2026-11-03,true,"Ward 2, Zone 4",High`;
  const rows = security.parseComplaintCSV(input, ['ID-1']);
  assert.equal(rows.length, 0);
  const imported = security.parseComplaintCSV(input);
  assert.equal(imported.length, 1);
  assert.equal(imported[0].repeat, true);
  assert.equal(imported[0].area, 'Ward 2, Zone 4');
  assert.equal(imported[0].text, 'Email [REDACTED] or call [REDACTED]');
});

test('CSV import bounds rows, file size, and field lengths', () => {
  const manyRows = `${requiredHeader}\n${Array.from({length: 5001}, (_, i) => `ID-${i},Bhopal,Water Supply,Leakage,Pending,text`).join('\n')}`;
  assert.throws(() => security.parseComplaintCSV(manyRows), /5,000/);
  assert.throws(() => security.parseCSV('x'.repeat(security.MAX_IMPORT_BYTES + 1)), /5 MB/);
  assert.throws(() => security.parseComplaintCSV(`${requiredHeader}\nID,${'D'.repeat(81)},Water Supply,Leakage,Pending,text`), /80 characters/);
});

test('CSV exports neutralize spreadsheet formulas', () => {
  assert.equal(security.csvCell('=HYPERLINK("https://bad")'), `"'=HYPERLINK(""https://bad"")"`);
  assert.equal(security.csvCell('normal text'), '"normal text"');
});
