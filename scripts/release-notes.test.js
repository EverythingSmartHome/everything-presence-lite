const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const releases = require('../release-notes.json');

function fixture(t, version) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'epl-notes-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  function generate(...args) {
    execFileSync(process.execPath, [path.join(__dirname, 'generate-firmware-index.js'),
      '--output-dir', dir, ...args], { stdio: 'pipe' });
    return JSON.parse(fs.readFileSync(path.join(dir, 'firmware-index.json')));
  }
  const preview = generate('--version', version);
  const variants = preview.firmwares.flatMap(f => f.variants);
  assert.equal(variants.length, 20);
  const ota = { path: 'esp32/app.ota.bin', md5: 'original' };
  const builds = [{ chipFamily: 'ESP32', parts: [{ path: 'factory.bin', offset: 0 }], ota }];
  const file = v => path.join(dir, v.manifestUrl);
  for (const variant of variants) {
    fs.writeFileSync(file(variant), JSON.stringify({ version, builds }));
  }
  return { preview, variants, file, builds, packaged: () => generate('--packaged') };
}

test('the published index uses the packaged project version, independent of min_version', t => {
  const { packaged, variants, file, builds } = fixture(t, '1.5.0');
  const index = packaged();
  assert.equal(index.product.latestVersion, '1.5.0');
  assert.equal(index.firmwares[0].version, '1.5.0');
  assert.equal(index.firmwares[0].releaseNotes, '');
  for (const v of variants) assert.deepEqual(JSON.parse(fs.readFileSync(file(v))).builds, builds);
});

for (const version of ['1.5.1', '1.6.0']) {
  test(`the Configurator and Home Assistant receive matching ${version} notes for all 20 variants`, t => {
    const notes = releases[version];
    const { packaged, variants, preview, file, builds } = fixture(t, version);
    const index = packaged();
    assert.equal(index.product.latestVersion, version);
    assert.equal(index.firmwares[0].releaseNotes, notes.summary);
    assert.deepEqual(index.firmwares, preview.firmwares);
    assert.equal(notes.release_url, `https://github.com/EverythingSmartHome/everything-presence-lite/blob/main/release-notes/${version}.md`);
    assert.ok(fs.existsSync(path.join(__dirname, `../release-notes/${version}.md`)));
    if (version === '1.6.0') {
      assert.deepEqual(Object.keys(notes.sensors), ['sen0609']);
      for (const summary of [notes.summary, notes.sensors.sen0609]) {
        assert.match(summary, /Breaking changes/);
        assert.match(summary, /previously disabled radar starts/);
        assert.match(summary, /10–600 seconds in 5-second steps/);
      }
    }
    const counts = {};
    for (const v of variants) {
      const sensor = v.requirements.sensor_variant;
      counts[sensor] = (counts[sensor] ?? 0) + 1;
      const summary = notes.sensors[sensor] ?? notes.summary;
      assert.equal(v.releaseNotes, summary);
      assert.equal(v.releaseUrl, notes.release_url);
      const expected = structuredClone(builds);
      Object.assign(expected[0].ota, { summary, release_url: notes.release_url });
      assert.deepEqual(JSON.parse(fs.readFileSync(file(v))).builds, expected);
    }
    assert.deepEqual(counts, { ld2450: 4, ld2410: 4, sen0395: 4, sen0609: 4, mr24hpc1: 4 });
  });

  test(`incomplete or mixed ${version} packages block publication before rewriting any manifest`, t => {
    const { packaged, variants, file, builds } = fixture(t, version);
    const last = file(variants.at(-1));
    fs.writeFileSync(last, JSON.stringify({ version: '2026.11.0', builds }));
    assert.throws(packaged, /Mixed firmware versions/);
    fs.writeFileSync(last, JSON.stringify({ version, builds: [] }));
    assert.throws(packaged, /Missing OTA payload/);
    fs.unlinkSync(last);
    assert.throws(packaged, /ENOENT/);
    assert.deepEqual(JSON.parse(fs.readFileSync(file(variants[0]))).builds, builds);
  });
}
