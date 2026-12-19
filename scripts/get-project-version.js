const fs = require('node:fs');

// Follow the base file's two-space indentation without parsing ESPHome tags.
function getProjectVersion(yaml) {
  let inEsphome = false;
  let inProject = false;

  for (const line of yaml.split(/\r?\n/)) {
    if (/^\s*(#|$)/.test(line)) continue;
    if (/^\S/.test(line)) {
      inEsphome = /^esphome:\s*(#.*)?$/.test(line);
      inProject = false;
    } else if (/^  \S/.test(line)) {
      inProject = inEsphome && /^  project:\s*(#.*)?$/.test(line);
    } else if (inProject && /^    version:/.test(line)) {
      const match = line.match(/^    version:\s+(["']?)(\d+\.\d+\.\d+)\1(?:\s+#.*)?\s*$/);
      if (match) return match[2];
      break;
    }
  }

  throw new Error('Missing or invalid esphome.project.version (expected major.minor.patch)');
}

if (require.main === module) {
  const file = 'common/everything-presence-lite-base.yaml';
  try {
    console.log(getProjectVersion(fs.readFileSync(file, 'utf8')));
  } catch (error) {
    console.error(`::error file=${file}::${error.message}`);
    process.exitCode = 1;
  }
}

module.exports = getProjectVersion;
