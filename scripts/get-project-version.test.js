const assert = require('node:assert/strict');
const test = require('node:test');
const getProjectVersion = require('./get-project-version');

const base = `esphome:
  min_version: 2026.11.0
  project:
    name: Example
`;

test('reads the project version even when min_version comes first', () => {
  assert.equal(getProjectVersion(base + '    version: "1.5.0"'), '1.5.0');
  assert.equal(getProjectVersion(base + "    version: '1.5.1' # release"), '1.5.1');
  assert.equal(getProjectVersion(base + '    version: 1.5.1'), '1.5.1');
});

test('rejects missing, unrelated and malformed versions', () => {
  for (const suffix of [
    '',
    '  other:\n    version: 2.0.0',
    'other:\n  project:\n    version: 2.0.0',
    '    version: ""',
    '    version: 1.5',
    '    version: "1.5.1',
    '    version: 1.5.1/extra'
  ]) {
    assert.throws(() => getProjectVersion(base + suffix), /invalid esphome\.project\.version/);
  }
});
