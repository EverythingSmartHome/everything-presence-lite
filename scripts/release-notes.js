const fs = require('node:fs');
const path = require('node:path');

// Validate the whole set before changing any packaged files.
function readPackages(dir, variants, expectedCount) {
  const manifests = new Map();
  let version;
  for (const { manifestUrl } of variants) {
    const file = path.join(dir, manifestUrl);
    const manifest = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!/^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(manifest.version)) {
      throw new Error(`Invalid firmware version in ${file}`);
    }
    version ??= manifest.version;
    if (manifest.version !== version) {
      throw new Error(`Mixed firmware versions: expected ${version}, got ${manifest.version} in ${file}`);
    }
    if (!manifest.builds?.length || !manifest.builds.every(build => build.ota?.path)) {
      throw new Error(`Missing OTA payload in ${file}`);
    }
    manifests.set(manifestUrl, { file, manifest });
  }
  if (!version || manifests.size !== expectedCount) {
    throw new Error('Missing or duplicate Lite firmware variants');
  }
  return { version, manifests };
}

function applyReleaseNotes(index, packages, notes) {
  for (const release of index.firmwares) {
    const note = notes[release.version];
    if (!note) continue;
    if (typeof note.summary !== 'string' || !note.summary.trim() ||
        new URL(note.release_url).protocol !== 'https:') {
      throw new Error(`Invalid release notes for ${release.version}`);
    }
    // Older Configurators only display the channel-wide summary.
    release.releaseNotes = note.summary;
    for (const variant of release.variants) {
      const sensor = variant.requirements.sensor_variant;
      const summary = note.sensors?.[sensor] ?? note.summary;
      if (typeof summary !== 'string' || !summary.trim()) {
        throw new Error(`Invalid summary for ${sensor}`);
      }
      variant.releaseNotes = summary;
      variant.releaseUrl = note.release_url;
      if (!packages) continue;
      const { file, manifest } = packages.manifests.get(variant.manifestUrl);
      for (const { ota } of manifest.builds) {
        ota.summary = summary;
        ota.release_url = note.release_url;
      }
      fs.writeFileSync(file, JSON.stringify(manifest, null, 2) + '\n');
    }
  }
}

module.exports = { readPackages, applyReleaseNotes };
